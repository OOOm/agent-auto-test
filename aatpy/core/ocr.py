"""本地 OCR（可选后端，绝不联网）。

验证码识别是"试一试"的活：能认出就用，认不出就把图片交给用户。
所以这里只做两件事：找**本机已有**的 OCR 后端，跑它；没有后端就返回 None。

后端优先级（都不需要额外安装我们自己的依赖）：
1. `tesseract` 在 PATH 里（很多公司机装了）
2. Windows 10+ 自带的 Windows.Media.Ocr（通过 PowerShell 调 WinRT）
3. 都没有 → None（交给人工，不报错）

刻意不内嵌模型：模型动辄几十 MB，还要 onnxruntime 的原生 DLL——
那正是公司机应用控制会拦的东西。
"""
import shutil
import subprocess
import sys
from pathlib import Path

TIMEOUT = 20


def _run(cmd, timeout=TIMEOUT):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _tesseract(image: Path) -> str | None:
    if not shutil.which("tesseract"):
        return None
    # 验证码通常是纯数字/字母：限定字符集能显著减少噪声
    out = _run(["tesseract", str(image), "stdout", "--psm", "7",
                "-c", "tessedit_char_whitelist=0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"])
    return out.strip() if out else None


def _windows_ocr(image: Path) -> str | None:
    if sys.platform != "win32":
        return None
    ps = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
        "$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
        f"$f=[Windows.Storage.StorageFile]::GetFileFromPathAsync('{image}').AsTask();"
        "$f.Wait();$s=$f.Result.OpenAsync(0).AsTask();$s.Wait();"
        "$d=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
        "$r=$d.RecognizeAsync($s.Result).AsTask();$r.Wait();Write-Output $r.Result.Text"
    )
    out = _run(["powershell", "-NoProfile", "-Command", ps])
    return out.strip() if out else None


BACKENDS = (("tesseract", _tesseract), ("windows-ocr", _windows_ocr))


def available() -> list[str]:
    """本机可用的 OCR 后端名（给 doctor 用）。"""
    names = []
    if shutil.which("tesseract"):
        names.append("tesseract")
    if sys.platform == "win32":
        names.append("windows-ocr")
    return names


def normalize(text: str | None) -> str | None:
    """只留字母数字：验证码里不会有点号引号之类的东西。"""
    if not text:
        return None
    cleaned = "".join(ch for ch in text if ch.isalnum())
    return cleaned or None


def recognize(image: Path) -> tuple[str | None, str]:
    """返回 (识别结果, 用的后端名)；都不行就是 (None, "")。"""
    if not Path(image).is_file():
        return None, ""
    for name, backend in BACKENDS:
        try:
            text = normalize(backend(Path(image)))
        except Exception:
            continue
        if text:
            return text, name
    return None, ""
