"""Safe local storage and metadata operations for user files."""

from io import BytesIO
import logging
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import uuid
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader

from database.file_repository import FileRepository, StoredFile
from services.settings_service import SettingsService


logger = logging.getLogger(__name__)
MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10000
MAX_ARCHIVE_UNCOMPRESSED_SIZE = 200 * 1024 * 1024
MAX_EXTRACTED_TEXT = 100000
ALLOWED_EXTENSIONS = {
    ".pdf",
    ".txt",
    ".docx",
    ".xlsx",
    ".csv",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".zip",
}
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class FileService:
    def __init__(
        self,
        repository: FileRepository,
        storage_root: str | Path | None = None,
        max_file_size: int = MAX_FILE_SIZE,
    ) -> None:
        self.repository = repository
        self.storage_root = (
            Path(storage_root).resolve()
            if storage_root is not None
            else Path(__file__).resolve().parents[1] / "storage"
        )
        self.max_file_size = max_file_size

    @staticmethod
    def _validate_id(file_id: int) -> None:
        if isinstance(file_id, bool) or not isinstance(file_id, int) or file_id <= 0:
            raise ValueError("شناسه فایل باید عدد صحیح مثبت باشد.")

    @staticmethod
    def _safe_original_name(filename: str) -> str:
        if "/" in filename or "\\" in filename:
            raise ValueError("نام فایل نباید شامل مسیر یا جابه‌جایی پوشه باشد.")
        basename = filename.replace("\\", "/").split("/")[-1]
        basename = _CONTROL_CHARS.sub("", basename).strip()
        if not basename or basename in {".", ".."} or len(basename) > 255:
            raise ValueError("نام فایل معتبر نیست.")
        return basename

    @staticmethod
    def _category(extension: str) -> str:
        if extension in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            return "images"
        if extension == ".zip":
            return "archives"
        return "documents"

    @staticmethod
    def _validate_zip(raw: bytes) -> list[str]:
        try:
            with ZipFile(BytesIO(raw)) as archive:
                entries = archive.infolist()
                if len(entries) > MAX_ARCHIVE_ENTRIES:
                    raise ValueError("تعداد فایل‌های داخل ZIP بیش از حد مجاز است.")
                total_size = sum(entry.file_size for entry in entries)
                if total_size > MAX_ARCHIVE_UNCOMPRESSED_SIZE:
                    raise ValueError("حجم بازشده ZIP بیش از حد مجاز است.")
                names: list[str] = []
                for entry in entries:
                    name = entry.filename
                    posix = PurePosixPath(name.replace("\\", "/"))
                    windows = PureWindowsPath(name)
                    if (
                        "\x00" in name
                        or posix.is_absolute()
                        or windows.is_absolute()
                        or windows.drive
                        or ".." in posix.parts
                    ):
                        raise ValueError(
                            "مسیر نامطمئن در ZIP پیدا شد؛ فایل ذخیره نشد."
                        )
                    names.append(name)
                return names
        except BadZipFile as error:
            raise ValueError("ساختار فایل ZIP معتبر نیست.") from error

    @staticmethod
    def _extract_text(raw: bytes, extension: str, zip_names: list[str]) -> str | None:
        try:
            if extension in {".txt", ".csv"}:
                text = raw.decode("utf-8-sig")
            elif extension == ".pdf":
                reader = PdfReader(BytesIO(raw), strict=False)
                text = "\n".join(
                    (page.extract_text() or "") for page in reader.pages[:100]
                )
            elif extension == ".docx":
                if "word/document.xml" not in zip_names:
                    return None
                with ZipFile(BytesIO(raw)) as archive:
                    root = ET.fromstring(archive.read("word/document.xml"))
                text = " ".join(
                    node.text or ""
                    for node in root.iter()
                    if node.tag.endswith("}t")
                )
            elif extension == ".xlsx":
                with ZipFile(BytesIO(raw)) as archive:
                    shared_strings = []
                    if "xl/sharedStrings.xml" in zip_names:
                        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                        shared_strings = [
                            "".join(
                                node.text or ""
                                for node in item.iter()
                                if node.tag.endswith("}t")
                            )
                            for item in root
                        ]
                    pieces: list[str] = []
                    worksheet_names = sorted(
                        name
                        for name in zip_names
                        if name.startswith("xl/worksheets/") and name.endswith(".xml")
                    )
                    for name in worksheet_names[:20]:
                        root = ET.fromstring(archive.read(name))
                        for cell in root.iter():
                            if not cell.tag.endswith("}c"):
                                continue
                            value = next(
                                (
                                    child.text
                                    for child in cell
                                    if child.tag.endswith("}v")
                                ),
                                None,
                            )
                            if value is None:
                                continue
                            if cell.attrib.get("t") == "s":
                                try:
                                    value = shared_strings[int(value)]
                                except (ValueError, IndexError):
                                    continue
                            pieces.append(value)
                    text = "\n".join(pieces)
            else:
                return None
        except (UnicodeDecodeError, BadZipFile, ET.ParseError, OSError, ValueError):
            logger.info("File text extraction was skipped for a supported format.")
            return None
        normalized = text.strip()
        return normalized[:MAX_EXTRACTED_TEXT] if normalized else None

    def store_file(
        self,
        user_id: int,
        filename: str,
        raw: bytes,
        declared_mime_type: str | None = None,
    ) -> StoredFile:
        SettingsService.validate_user_id(user_id)
        if not isinstance(raw, bytes) or not raw:
            raise ValueError("فایل خالی یا نامعتبر است.")
        if len(raw) > self.max_file_size:
            raise ValueError("حجم فایل از سقف ۲۰ مگابایت بیشتر است.")
        original_name = self._safe_original_name(filename)
        extension = Path(original_name).suffix.casefold()
        if extension not in ALLOWED_EXTENSIONS:
            raise ValueError("این نوع فایل پشتیبانی نمی‌شود.")
        if declared_mime_type and declared_mime_type.startswith("application/x-executable"):
            raise ValueError("فایل اجرایی قابل ذخیره‌سازی نیست.")
        zip_names: list[str] = []
        if extension in {".zip", ".docx", ".xlsx"}:
            zip_names = self._validate_zip(raw)

        category = self._category(extension)
        user_root = self.storage_root / "users" / str(user_id)
        target_directory = user_root / category
        target_directory.mkdir(parents=True, exist_ok=True)
        stored_filename = f"{uuid.uuid4().hex}{extension}"
        target_path = target_directory / stored_filename
        relative_path = target_path.relative_to(self.storage_root).as_posix()
        extracted_text = self._extract_text(raw, extension, zip_names)
        temporary_path = target_directory / f".{stored_filename}.tmp"
        try:
            temporary_path.write_bytes(raw)
            os.replace(temporary_path, target_path)
            return self.repository.create(
                user_id,
                original_name,
                stored_filename,
                extension.lstrip("."),
                len(raw),
                relative_path,
                category,
                extracted_text,
            )
        except Exception:
            temporary_path.unlink(missing_ok=True)
            target_path.unlink(missing_ok=True)
            raise

    def get_file(self, user_id: int, file_id: int) -> StoredFile | None:
        SettingsService.validate_user_id(user_id)
        self._validate_id(file_id)
        return self.repository.get(user_id, file_id)

    def get_local_path(self, user_id: int, file_id: int) -> Path | None:
        stored = self.get_file(user_id, file_id)
        if stored is None:
            return None
        user_root = (self.storage_root / "users" / str(user_id)).resolve()
        candidate = (self.storage_root / stored.file_path).resolve()
        if not candidate.is_relative_to(user_root):
            raise ValueError("مسیر فایل خارج از پوشه کاربر است.")
        return candidate

    def list_files(
        self,
        user_id: int,
        file_type: str | None = None,
        query: str | None = None,
        limit: int = 100,
    ) -> list[StoredFile]:
        SettingsService.validate_user_id(user_id)
        if isinstance(limit, bool) or not 1 <= limit <= 500:
            raise ValueError("تعداد فایل‌ها باید بین ۱ تا ۵۰۰ باشد.")
        if file_type is not None:
            normalized = file_type.strip().casefold().lstrip(".")
            if normalized not in {item.lstrip(".") for item in ALLOWED_EXTENSIONS}:
                raise ValueError("نوع فایل معتبر نیست.")
            file_type = normalized
        if query is not None and len(query) > 255:
            raise ValueError("عبارت جست‌وجو بیش از حد طولانی است.")
        return self.repository.list_for_user(
            user_id, file_type, query.strip() if query else None, limit
        )

    def delete_file(self, user_id: int, file_id: int) -> bool:
        path = self.get_local_path(user_id, file_id)
        if path is None:
            return False
        path.unlink(missing_ok=True)
        return self.repository.delete(user_id, file_id)
