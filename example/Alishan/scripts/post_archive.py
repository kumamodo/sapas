"""
Sapas Post-Run Example: Pack output/<SN> into ZIP archive (with optional local cleanup).

Executed by Sapas Runner in an isolated subprocess AFTER all DUT log handles are closed
and the standalone HTML report is generated.

Uses Python standard library only (zipfile, shutil, pathlib, argparse).
Declared inside a `.flow` file under the `post_run` block:

    post_run
        action post_archive.py
        # action post_archive.py --dest D:\\FactoryArchive --delete-local
    end
"""

import argparse
import os
import shutil
import sys
import zipfile
from pathlib import Path


def pack_directory_to_zip(source_dir: Path, zip_path: Path) -> int:
    """Packs all files under source_dir into zip_path using built-in zipfile (DEFLATED)."""
    file_count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(source_dir.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(source_dir))
                file_count += 1
    return file_count


def upload_archive(local_zip: Path, dest_dir: Path, final_name: str) -> Path:
    """
    Copies the ZIP archive into dest_dir and verifies file size integrity.

    Tip: To upload to a real factory FTP server, replace this function using
    Python's built-in `ftplib.FTP` (no third-party packages required):

        from ftplib import FTP
        with FTP("192.168.1.50") as ftp:
            ftp.login("user", "password")
            with local_zip.open("rb") as fh:
                ftp.storbinary(f"STOR {final_name}", fh)
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    remote_path = dest_dir / final_name
    shutil.copy2(local_zip, remote_path)

    if remote_path.stat().st_size != local_zip.stat().st_size:
        raise IOError(
            f"Archive size mismatch: local={local_zip.stat().st_size}, dest={remote_path.stat().st_size}"
        )
    return remote_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Sapas post-run ZIP archiver and optional local cleanup.")
    parser.add_argument(
        "--dest",
        default="",
        help="Destination folder for archived ZIPs (default: <workspace>/output/_archive)",
    )
    parser.add_argument(
        "--delete-local",
        action="store_true",
        help="Delete local output/<SN> folder after archive upload succeeds",
    )
    args = parser.parse_args()

    sn = os.environ.get("SAPAS_SN", "").strip()
    output_dir_raw = os.environ.get("SAPAS_OUTPUT_DIR", "").strip()
    status = os.environ.get("SAPAS_STATUS", "UNKNOWN").strip()
    result = os.environ.get("SAPAS_RESULT", "UNKNOWN").strip()

    if not output_dir_raw:
        print("[ERROR] SAPAS_OUTPUT_DIR environment variable is missing.")
        return 1

    output_dir = Path(output_dir_raw)
    if not output_dir.exists() or not output_dir.is_dir():
        print(f"[ERROR] Output directory not found: {output_dir}")
        return 1

    zip_filename = f"{sn}.zip" if sn else f"{output_dir.name}.zip"
    dest_dir = Path(args.dest) if args.dest else (output_dir.parent / "_archive")
    staging_zip = output_dir.parent / f".staging_{zip_filename}"

    print(f"[POST-RUN] Archiving SN={sn} | Result={result} (Status={status})")
    print(f"[POST-RUN] Source: {output_dir}")

    try:
        # 1. Pack ZIP outside source directory
        file_count = pack_directory_to_zip(output_dir, staging_zip)
        zip_kb = staging_zip.stat().st_size / 1024.0
        print(f"[1/3] Packed {file_count} file(s) -> {zip_filename} ({zip_kb:.1f} KB)")

        # 2. Transfer to destination (replace with ftplib.FTP / HTTP / SMB in production)
        uploaded_path = upload_archive(staging_zip, dest_dir, zip_filename)
        print(f"[2/3] Archive saved & verified -> {uploaded_path}")

        # 3. Optional local cleanup (only runs after steps 1 & 2 succeed)
        if args.delete_local:
            shutil.rmtree(output_dir)
            print(f"[3/3] Deleted local folder: {output_dir}")
        else:
            print(f"[3/3] Local folder preserved (pass --delete-local to remove): {output_dir}")

        return 0

    except Exception as exc:
        print(f"[ERROR] Post-run archive failed: {exc}")
        return 1

    finally:
        if staging_zip.exists():
            try:
                staging_zip.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
