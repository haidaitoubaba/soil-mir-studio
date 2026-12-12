"""Build the offline User Manual: python scripts/build_user_manual.py [output.html]"""
import sys

from soil_mir.user_manual import BUILT, ManualError, write

if __name__ == "__main__":
    try:
        print(write(sys.argv[1] if len(sys.argv) > 1 else BUILT))
    except ManualError as exc:
        raise SystemExit(f"User Manual build failed: {exc}")
