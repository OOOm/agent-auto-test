"""最小 zip 读取器：只为解析 xlsx / docx（本质是 zip + XML）。

只用标准库 `zipfile`，不引第三方依赖。不支持 zip64（>4GB）与加密条目：
Office 文件正常不会触发，碰到就明确报错。
"""
import io
import zipfile


def read_zip(data: bytes) -> dict[str, bytes]:
    """返回 {条目名: 内容}。坏 zip / 加密条目抛 ValueError。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as err:
        raise ValueError("不是有效的 zip/docx/xlsx：找不到中央目录") from err

    files: dict[str, bytes] = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        if info.flag_bits & 0x1:
            raise ValueError(f"{info.filename} 是加密条目，无法解析")
        try:
            files[info.filename] = zf.read(info)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as err:
            raise ValueError(f"{info.filename} 解压失败：{err}") from err
    return files


def read_text(files: dict[str, bytes], name: str):
    """读 zip 里的文本条目（XML 一律 UTF-8）；不存在返回 None。"""
    entry = files.get(name)
    if entry is None:
        return None
    return entry.decode("utf-8", errors="replace").lstrip("\ufeff")


def find_entry(files: dict[str, bytes], needle: str):
    """模糊查找条目：有的工具会把路径写成 /xl/... 或反斜杠。"""
    def norm(p: str) -> str:
        return p.replace("\\", "/").lstrip("/")

    target = norm(needle)
    for key, value in files.items():
        if norm(key) == target:
            return value
    for key, value in files.items():
        if norm(key).endswith(target):
            return value
    return None
