import { runTag } from './env';

/**
 * 测试数据的唯一命名。三条规矩：
 * 1. 每个测试自己造数据，不依赖库里已有的记录；
 * 2. 名字带唯一标记，失败时能在页面上搜出来定位；
 * 3. 造了就要能收尸（UI 删不掉就记进 cleanup 清单，交给接口或人工）。
 */
export function uniqueName(prefix: string): string {
  const seq = Math.random().toString(36).slice(2, 6);
  return `${prefix}-${runTag}-${seq}`;
}

/** 当前时间的可读格式，用于断言回显（避免时区歧义，统一 zh-CN + 本地时区）。 */
export function today(now = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}
