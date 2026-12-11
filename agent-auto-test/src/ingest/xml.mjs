/**
 * 最小 XML 解析器：只覆盖 OOXML 用到的部分（元素、属性、文本、CDATA、注释、自闭合）。
 *
 * 不做的事：命名空间解析（保留前缀，按 localName 匹配）、DTD、实体扩展。
 * OOXML 里这些都用不到，真用到了也只会退化成"前缀不同"，按 localName 匹配仍然正确。
 */
const ENTITIES = {
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  nbsp: '\u00a0',
};

function decodeEntities(text) {
  if (!text.includes('&')) return text;
  return text.replace(/&(#x?[0-9a-fA-F]+|[a-zA-Z]+);/g, (whole, body) => {
    if (body[0] === '#') {
      const code = body[1] === 'x' || body[1] === 'X'
        ? Number.parseInt(body.slice(2), 16)
        : Number.parseInt(body.slice(1), 10);
      return Number.isFinite(code) ? String.fromCodePoint(code) : whole;
    }
    return ENTITIES[body] ?? whole;
  });
}

function findTagEnd(src, from) {
  let quote = null;
  for (let i = from + 1; i < src.length; i += 1) {
    const ch = src[i];
    if (quote) {
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === '>') {
      return i;
    }
  }
  return -1;
}

function parseAttrs(src) {
  const attrs = {};
  const re = /([A-Za-z_:][\w.:-]*)\s*=\s*("([^"]*)"|'([^']*)')/g;
  let m;
  while ((m = re.exec(src))) {
    attrs[m[1]] = decodeEntities(m[3] ?? m[4] ?? '');
  }
  return attrs;
}

export function parseXml(src) {
  const root = { name: '#document', attrs: {}, children: [], text: '' };
  const stack = [root];
  let i = 0;

  const pushText = (raw) => {
    if (!raw) return;
    const node = stack[stack.length - 1];
    node.text += decodeEntities(raw);
  };

  while (i < src.length) {
    const lt = src.indexOf('<', i);
    if (lt === -1) {
      pushText(src.slice(i));
      break;
    }
    if (lt > i) pushText(src.slice(i, lt));

    if (src.startsWith('<!--', lt)) {
      const end = src.indexOf('-->', lt);
      i = end === -1 ? src.length : end + 3;
      continue;
    }
    if (src.startsWith('<![CDATA[', lt)) {
      const end = src.indexOf(']]>', lt);
      pushText(src.slice(lt + 9, end === -1 ? src.length : end));
      i = end === -1 ? src.length : end + 3;
      continue;
    }
    if (src.startsWith('<?', lt) || src.startsWith('<!', lt)) {
      const end = src.indexOf('>', lt);
      i = end === -1 ? src.length : end + 1;
      continue;
    }

    const gt = findTagEnd(src, lt);
    if (gt === -1) break;
    const raw = src.slice(lt + 1, gt);

    if (raw.startsWith('/')) {
      if (stack.length > 1) stack.pop();
      i = gt + 1;
      continue;
    }

    const selfClosing = raw.endsWith('/');
    const body = selfClosing ? raw.slice(0, -1) : raw;
    const nameMatch = /^([^\s/>]+)([\s\S]*)$/.exec(body);
    if (!nameMatch) {
      i = gt + 1;
      continue;
    }

    const node = {
      name: nameMatch[1],
      attrs: parseAttrs(nameMatch[2]),
      children: [],
      text: '',
    };
    stack[stack.length - 1].children.push(node);
    if (!selfClosing) stack.push(node);
    i = gt + 1;
  }

  return root;
}

export const localName = (node) => (node.name.includes(':') ? node.name.split(':').pop() : node.name);

export function child(node, name) {
  if (!node) return null;
  return node.children.find((c) => localName(c) === name) ?? null;
}

export function children(node, name) {
  if (!node) return [];
  return node.children.filter((c) => localName(c) === name);
}

/** 深度优先找所有同名后代。 */
export function findAll(node, name, out = []) {
  if (!node) return out;
  for (const c of node.children) {
    if (localName(c) === name) out.push(c);
    findAll(c, name, out);
  }
  return out;
}

export function first(node, name) {
  return findAll(node, name, [])[0] ?? null;
}

/** 节点及其所有后代的文本拼接（w:t、a:t 这类叶子都在里面）。 */
export function deepText(node) {
  if (!node) return '';
  let out = node.text ?? '';
  for (const c of node.children) out += deepText(c);
  return out;
}

/** 只取当前层叶子文本，用于 <w:p> 这类"段落 > 多个 run"的结构。 */
export function leafText(node) {
  if (!node) return '';
  if (!node.children.length) return node.text ?? '';
  return node.children.map((c) => leafText(c)).join('');
}

/**
 * 忽略命名空间前缀读属性：OOXML 里同一个属性可能写成 w:val 也可能写成 val
 * （不同生成器、不同部件不一样）。按名字取，取不到再找 "前缀:名字"。
 */
export function attr(node, name) {
  if (!node) return undefined;
  if (node.attrs[name] !== undefined) return node.attrs[name];
  for (const [key, value] of Object.entries(node.attrs)) {
    if (key.endsWith(`:${name}`)) return value;
  }
  return undefined;
}
