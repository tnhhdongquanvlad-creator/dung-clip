#!/bin/bash
# Cài "Dựng Clip" trên một máy Mac mới. Chạy:  ./install.sh
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"

echo "==> 1/6 Kiểm tra Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo
  echo "Máy chưa có Homebrew (công cụ cài phần mềm cho Mac, miễn phí, cần để cài ffmpeg và Python)."
  echo "Script sẽ cài Homebrew bằng trình cài chính thức của brew.sh. Trong lúc cài:"
  echo "  • Khi hỏi 'Password:' → gõ MẬT KHẨU ĐĂNG NHẬP MÁY MAC rồi Enter"
  echo "    (gõ sẽ KHÔNG hiện chữ, cứ gõ xong bấm Enter là được)."
  echo "  • Khi hỏi 'Press RETURN to continue' → bấm Enter."
  echo "  • Nếu hiện cửa sổ cài 'Command Line Tools' → bấm Cài đặt (Install), đợi xong."
  echo "  • Mất khoảng 5–15 phút tuỳ mạng."
  echo
  read -r -p "Bấm Enter để cài Homebrew (hoặc Ctrl+C để huỷ)… " _ </dev/tty || true
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [ -x "$b" ]; then
      eval "$("$b" shellenv)"
      # so `brew` also works in new Terminal windows
      grep -qs "$b shellenv" ~/.zprofile || echo "eval \"\$($b shellenv)\"" >> ~/.zprofile
    fi
  done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "Cài Homebrew chưa xong. Mở Terminal mới rồi chạy lại:  cd \"$DIR\" && bash install.sh"
  exit 1
fi

echo "==> 2/6 Cài ffmpeg và Python 3.12 (bỏ qua nếu đã có)"
brew list ffmpeg >/dev/null 2>&1 || brew install ffmpeg
brew list python@3.12 >/dev/null 2>&1 || brew install python@3.12
PY="$(brew --prefix python@3.12)/bin/python3.12"

echo "==> 3/6 Tạo môi trường Python và cài thư viện (lần đầu mất vài phút)"
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -r requirements.txt

echo "==> 4/6 Tải âm thanh hiệu ứng (SFX) từ nguồn gốc"
.venv/bin/python - <<'PY'
import json, pathlib, urllib.request
d = pathlib.Path("assets/sfx")
for role, v in json.load(open(d / "kit.json")).items():
    f = pathlib.Path(v["file"])
    if not f.exists():
        print("   tải", f.name)
        urllib.request.urlretrieve(v["source"], f)
PY

echo "==> 5/6 Tải mô hình tách nền BiRefNet (~900 MB, chỉ lần đầu)"
.venv/bin/python -c "from rembg import new_session; new_session('birefnet-general', providers=['CPUExecutionProvider'])"

echo "==> 6/6 Đóng gói app và chép vào /Applications"
rm -rf app/build app/dist
(cd app && ../.venv/bin/python setup.py py2app -A >/dev/null)
rm -rf "/Applications/Dựng Clip.app"
cp -R "app/dist/Dựng Clip.app" /Applications/
echo
echo "Xong! Mở Launchpad hoặc Finder > Applications > Dựng Clip."
echo "Lưu ý: app chạy code trong thư mục $DIR, đừng xoá hay di chuyển thư mục này."
echo "Muốn cập nhật bản mới: cd \"$DIR\" && git pull && ./install.sh"
