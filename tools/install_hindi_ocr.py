"""Install Hindi OCR data without admin rights.

Downloads hin.traineddata into the project's own tessdata\\ folder and copies the English data next to it.
The app automatically uses this folder when it exists (no change to Program Files needed).

Run:  scripts\\1c_install_hindi_ocr.bat
"""
import shutil
import sys
import urllib.request
from pathlib import Path

from common import config  # noqa: E402

URL = "https://github.com/tesseract-ocr/tessdata/raw/main/{lang}.traineddata"
DEST = config.ROOT / "tessdata"


def main() -> None:
    DEST.mkdir(exist_ok=True)
    system_tessdata = Path(config.TESSERACT_CMD).parent / "tessdata"
    for lang in ("eng", "osd"):
        src = system_tessdata / f"{lang}.traineddata"
        if src.exists() and not (DEST / src.name).exists():
            shutil.copy2(src, DEST / src.name)
            print(f"  copied {src.name} from {system_tessdata}")
    for lang in ("hin", "eng"):
        target = DEST / f"{lang}.traineddata"
        if target.exists() and target.stat().st_size > 100_000:
            print(f"  {target.name} already present ({target.stat().st_size // 1024} KB)")
            continue
        print(f"  downloading {lang}.traineddata ...")
        tmp = target.with_suffix(".part")
        urllib.request.urlretrieve(URL.format(lang=lang), tmp)
        if tmp.stat().st_size < 100_000:
            tmp.unlink()
            sys.exit(f"ERROR: download of {lang}.traineddata looks wrong. Download it manually from "
                     f"{URL.format(lang=lang)} into {DEST}")
        tmp.replace(target)
        print(f"  saved {target} ({target.stat().st_size // 1024} KB)")
    print(f"\nDone. Hindi OCR data is in {DEST}. Run scripts\\0_check_prereqs.bat again.")


if __name__ == "__main__":
    main()
