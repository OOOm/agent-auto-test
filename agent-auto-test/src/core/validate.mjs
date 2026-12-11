/**
 * 最小 JSON Schema 校验器（零依赖）。
 *
 * 只支持本项目实际用到的子集：type / required / properties / items / enum /
 * pattern / const / minimum / maximum。够用即可——公司机器装不上 ajv，
 * 而"格式合同"的价值在于能跑，不在于覆盖整个标准。
 *
 * 设计见 docs/08-IMPLEMENTATION.md 与 docs/03-DATA-MODEL.md。
 */
import { readFileSync, readdirSync } from 'node:fs';
import { AatError } from './errors.mjs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const SCHEMA_DIR = join(here, '..', '..', 'schemas');

const typeOf = (v) => {
  if (v === null) return 'null';
  if (Array.isArray(v)) return 'array';
  if (Number.isInteger(v)) return 'integer';
  return typeof v;
};

const matchesType = (v, want) => {
  const actual = typeOf(v);
  if (want === 'number') return actual === 'number' || actual === 'integer';
  if (want === 'integer') return actual === 'integer';
  return actual === want;
};

function validateNode(value, schema, path, errors) {
  if (!schema || typeof schema !== 'object') return;

  if (schema.const !== undefined && value !== schema.const) {
    errors.push({ path, msg: `应为常量 ${JSON.stringify(schema.const)}，实际 ${JSON.stringify(value)}` });
  }
  if (schema.enum && !schema.enum.includes(value)) {
    errors.push({ path, msg: `应为 ${schema.enum.join(' | ')} 之一，实际 ${JSON.stringify(value)}` });
  }
  if (schema.type) {
    const want = Array.isArray(schema.type) ? schema.type : [schema.type];
    if (!want.some((t) => matchesType(value, t))) {
      errors.push({ path, msg: `类型应为 ${want.join(' | ')}，实际 ${typeOf(value)}` });
      return; // 类型不对，后续检查没意义
    }
  }
  if (typeof value === 'string' && schema.pattern && !new RegExp(schema.pattern).test(value)) {
    errors.push({ path, msg: `不匹配 ${schema.pattern}：${JSON.stringify(value)}` });
  }
  if (typeof value === 'number') {
    if (schema.minimum !== undefined && value < schema.minimum) errors.push({ path, msg: `小于最小值 ${schema.minimum}` });
    if (schema.maximum !== undefined && value > schema.maximum) errors.push({ path, msg: `大于最大值 ${schema.maximum}` });
  }
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    for (const key of schema.required ?? []) {
      if (value[key] === undefined) errors.push({ path: path ? `${path}.${key}` : key, msg: '必填字段缺失' });
    }
    for (const [key, sub] of Object.entries(schema.properties ?? {})) {
      if (value[key] !== undefined) {
        validateNode(value[key], sub, path ? `${path}.${key}` : key, errors);
      }
    }
  }
  if (Array.isArray(value) && schema.items) {
    value.forEach((item, i) => validateNode(item, schema.items, `${path}[${i}]`, errors));
  }
}

/** 校验一个值；返回 { valid, errors } */
export function validate(value, schema) {
  const errors = [];
  validateNode(value, schema, '', errors);
  return { valid: errors.length === 0, errors };
}

const cache = new Map();

/** 按名字取 schema（facts/plan/run/triage/decision/log） */
export function loadSchema(name) {
  if (cache.has(name)) return cache.get(name);
  const p = join(SCHEMA_DIR, `${name}.schema.json`);
  const schema = JSON.parse(readFileSync(p, 'utf8'));
  cache.set(name, schema);
  return schema;
}

export const schemaNames = () => readdirSync(SCHEMA_DIR).filter((f) => f.endsWith('.schema.json')).map((f) => f.replace(/\.schema\.json$/, '')).sort();

/** 便于命令层：校验失败直接抛 content.*（exit 1） */
export function assertValid(name, value, errFactory) {
  const { valid, errors } = validate(value, loadSchema(name));
  if (!valid) {
    if (errFactory) throw errFactory(errors);
    const e = new Error(`${name} 校验失败：\n${errors.map((x) => `  - ${x.path || '(root)'}: ${x.msg}`).join('\n')}`);
    e.errors = errors;
    throw e;
  }
  return value;
}

/**
 * 版本闸：读到比自己新的 schemaVersion 直接 exit 3，不做"尽力而为"的解析
 * （静默降级会让归因结论失真，见 docs/03-DATA-MODEL.md）。
 */
export const SUPPORTED_SCHEMA_VERSION = 1;

export function checkVersion(doc) {
  const v = doc?.schemaVersion;
  if (v === undefined) return doc;
  if (v > SUPPORTED_SCHEMA_VERSION) {
    throw new AatError(
      'env.schema-too-new',
      `schemaVersion=${v} 比当前工具支持的 ${SUPPORTED_SCHEMA_VERSION} 新，请升级 aat`,
      { fix: '升级 skill（install.sh / install.ps1），或把产物换回旧版本；不要硬读新格式', detail: { found: v, supported: SUPPORTED_SCHEMA_VERSION } },
    );
  }
  return doc;
}
