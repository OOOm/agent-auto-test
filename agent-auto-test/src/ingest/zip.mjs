/**
 * 最小 zip 读取器：只为解析 xlsx / docx（本质是 zip + XML）。
 *
 * 为什么不用 npm 包：公司机器常常装不上依赖。xlsx/docx 只需要"解压 + 读 XML"，
 * Node 自带 zlib 就够，200 行换掉两个第三方包。
 *
 * 不支持：zip64（>4GB）、加密条目。Office 文件正常不会触发，碰到就明确报错。
 */
import { inflateRawSync } from 'node:zlib';

const EOCD_SIG = 0x06054b50;
const CD_SIG = 0x02014b50;

export function readZip(buf) {
  const eocd = findEocd(buf);
  if (eocd < 0) throw new Error('不是有效的 zip/docx/xlsx：找不到中央目录');

  const count = buf.readUInt16LE(eocd + 10);
  let off = buf.readUInt32LE(eocd + 16);
  const files = new Map();

  for (let i = 0; i < count; i += 1) {
    if (off + 46 > buf.length || buf.readUInt32LE(off) !== CD_SIG) {
      throw new Error(`zip 中央目录损坏（第 ${i + 1} 项，偏移 ${off}）`);
    }
    const flags = buf.readUInt16LE(off + 8);
    const method = buf.readUInt16LE(off + 10);
    const compSize = buf.readUInt32LE(off + 20);
    const nameLen = buf.readUInt16LE(off + 28);
    const extraLen = buf.readUInt16LE(off + 30);
    const commentLen = buf.readUInt16LE(off + 32);
    const localOff = buf.readUInt32LE(off + 42);
    const name = buf
      .subarray(off + 46, off + 46 + nameLen)
      .toString(flags & 0x800 ? 'utf8' : 'latin1');

    if (flags & 0x1) throw new Error(`${name} 是加密条目，无法解析`);

    const lnameLen = buf.readUInt16LE(localOff + 26);
    const lextraLen = buf.readUInt16LE(localOff + 28);
    const dataStart = localOff + 30 + lnameLen + lextraLen;
    const raw = buf.subarray(dataStart, dataStart + compSize);

    files.set(name, method === 0 ? raw : inflateRawSync(raw));
    off += 46 + nameLen + extraLen + commentLen;
  }

  return files;
}

function findEocd(buf) {
  const min = Math.max(0, buf.length - 22 - 0xffff);
  for (let i = buf.length - 22; i >= min; i -= 1) {
    if (buf.readUInt32LE(i) === EOCD_SIG) return i;
  }
  return -1;
}

/** 读 zip 里的文本条目（XML 一律 UTF-8）。 */
export function readText(files, name) {
  const entry = files.get(name);
  if (!entry) return null;
  return entry.toString('utf8');
}

/** 模糊查找条目：有的工具会把路径写成 /xl/... 或反斜杠。 */
export function findEntry(files, needle) {
  const norm = (p) => p.replace(/\\/g, '/').replace(/^\//, '');
  const target = norm(needle);
  for (const key of files.keys()) {
    if (norm(key) === target) return files.get(key);
  }
  for (const key of files.keys()) {
    if (norm(key).endsWith(target)) return files.get(key);
  }
  return null;
}
