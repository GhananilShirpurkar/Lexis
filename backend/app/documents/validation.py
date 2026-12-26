import os
from datetime import datetime, timedelta
from fastapi import HTTPException, status, UploadFile

ALLOWED_EXTENSIONS = {
    ".pdf", 
    ".docx", 
    ".doc", 
    ".xlsx", 
    ".xls", 
    ".pptx", 
    ".ppt", 
    ".md", 
    ".html", 
    ".htm", 
    ".txt"
}

ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.ms-powerpoint",
    "text/markdown",
    "text/plain",
    "text/html",
}

# Magic byte signatures for document formats (first bytes of the file)
DOCUMENT_MAGIC_BYTES = {
    ".pdf": b"%PDF",
    ".docx": b"PK\x03\x04",   # ZIP-based OpenXML
    ".doc": b"\xD0\xCF\x11\xE0",  # OLE2 Compound Document
    ".xlsx": b"PK\x03\x04",   # ZIP-based OpenXML
    ".xls": b"\xD0\xCF\x11\xE0",  # OLE2 Compound Document
    ".pptx": b"PK\x03\x04",   # ZIP-based OpenXML
    ".ppt": b"\xD0\xCF\x11\xE0",  # OLE2 Compound Document
    ".md": None,  # Plain text - no magic bytes
    ".html": None,  # Plain text - no magic bytes
    ".htm": None,  # Plain text - no magic bytes
    ".txt": None,  # Plain text - no magic bytes
}


def _has_valid_document_signature(contents: bytes, content_type: str, filename: str) -> bool:
    """Verifies leading magic bytes to reject spoofed Content-Type or extension.

    Only checks formats with identifiable magic bytes. Plain text formats
    (md, html, txt) are exempt since they have no fixed signature.
    """
    _, ext = os.path.splitext(filename.lower())
    expected_sig = DOCUMENT_MAGIC_BYTES.get(ext)

    # No signature defined for this extension — skip magic byte check
    if expected_sig is None:
        return True

    if not contents:
        return False

    return contents.startswith(expected_sig)


def validate_file(filename: str, content_type: str) -> None:
    """Validate that the file extension and MIME type belong to the whitelist.
    Explicitly rejects image, audio, and video types.
    """
    _, ext = os.path.splitext(filename.lower())
    
    # 1. Explicit reject of media formats
    if content_type.startswith(("image/", "audio/", "video/")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "INVALID_FILE_TYPE",
                    "message": "Media files (images, audio, video) are not supported."
                }
            }
        )

    # 2. Whitelist check
    if ext not in ALLOWED_EXTENSIONS or content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "INVALID_FILE_TYPE",
                    "message": f"File format '{ext}' with MIME type '{content_type}' is not supported."
                }
            }
        )


async def validate_file_signature(file: UploadFile, filename: str, content_type: str) -> None:
    """Verify that the file's actual content matches its declared type via magic bytes.

    Reads the first 8 bytes of the file and checks against known magic byte
    signatures. The file pointer is reset to position 0 after reading.
    """
    _, ext = os.path.splitext(filename.lower())
    expected_sig = DOCUMENT_MAGIC_BYTES.get(ext)

    # No signature defined for plain text formats — skip
    if expected_sig is None:
        return

    # Reset file pointer to start (in case the file was already read)
    await file.seek(0)

    # Read first 8 bytes for signature check
    header = await file.read(8)
    await file.seek(0)  # Reset file pointer for subsequent reads

    if not header.startswith(expected_sig):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "INVALID_FILE_SIGNATURE",
                    "message": f"File contents do not match the declared type '{content_type}'. "
                               f"Possible spoofed file upload."
                }
            }
        )

async def validate_file_size(file: UploadFile, content_length: int | None = None) -> None:
    """Validate that the uploaded file size is between 1 byte and 50 MB.
    Checks the Content-Length header first (fail-fast), then verifies actual read bytes (failsafe).
    """
    MAX_SIZE = 50 * 1024 * 1024  # 50 MB
    
    # 1. Fail-fast using Content-Length header if provided
    if content_length is not None:
        if content_length <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": {
                        "code": "EMPTY_FILE",
                        "message": "File is empty."
                    }
                }
            )
        if content_length > MAX_SIZE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": {
                        "code": "FILE_TOO_LARGE",
                        "message": "File size exceeds the 50 MB maximum limit."
                    }
                }
            )
            
    # 2. Failsafe: check actual file size on the UploadFile object
    actual_size = file.size
    if actual_size is None:
        # Fallback if size attribute is not populated
        await file.seek(0, os.SEEK_END)
        actual_size = await file.tell()
        await file.seek(0)
        
    if actual_size <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "EMPTY_FILE",
                    "message": "File is empty."
                }
            }
        )
        
    if actual_size > MAX_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "FILE_TOO_LARGE",
                    "message": "File size exceeds the 50 MB maximum limit."
                }
            }
        )


def calculate_expiry(uploaded_at: datetime) -> datetime:
    """Calculate the expiry date, which is exactly 7 days after the uploaded_at timestamp."""
    return uploaded_at + timedelta(days=7)
