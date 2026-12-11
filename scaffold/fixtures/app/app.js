/* 演示页的公共逻辑：用 localStorage 假装后端，仅用于脚手架自检。 */
const SESSION_KEY = 'demo.session';
const TASKS_KEY = 'demo.tasks';
const PAGE_SIZE = 3;

const SEED = [
  { title: '对账单核对', status: '进行中', createdAt: '2026-11-02' },
  { title: '月度报表复核', status: '待办', createdAt: '2026-11-05' },
  { title: '权限矩阵梳理', status: '已完成', createdAt: '2026-11-08' },
  { title: '接口超时排查', status: '待办', createdAt: '2026-11-11' },
  { title: '登录页改版验收', status: '进行中', createdAt: '2026-11-14' },
];

function seedTasks() {
  if (!localStorage.getItem(TASKS_KEY)) {
    localStorage.setItem(TASKS_KEY, JSON.stringify(SEED));
  }
}

function readTasks() {
  try {
    return JSON.parse(localStorage.getItem(TASKS_KEY) || '[]');
  } catch {
    return [];
  }
}

function writeTasks(tasks) {
  localStorage.setItem(TASKS_KEY, JSON.stringify(tasks));
}

/** 未登录直接踢回登录页——这样 storageState 有没有生效一眼能看出来。 */
function requireLogin() {
  if (!localStorage.getItem(SESSION_KEY)) {
    location.replace('index.html');
    return false;
  }
  return true;
}

function login(user, pass) {
  if (user === 'tester' && pass === 'Test@1234') {
    localStorage.setItem(SESSION_KEY, JSON.stringify({ user, at: Date.now() }));
    return true;
  }
  return false;
}

function logout() {
  localStorage.removeItem(SESSION_KEY);
  location.replace('index.html');
}

window.demo = {
  seedTasks,
  readTasks,
  writeTasks,
  requireLogin,
  login,
  logout,
  PAGE_SIZE,
};
