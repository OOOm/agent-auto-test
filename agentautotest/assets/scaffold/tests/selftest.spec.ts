import { expect, test } from '@playwright/test';
import { uniqueName } from '../support/data';
import { TaskListPage } from '../support/pages/TaskListPage';

/**
 * 脚手架自检：对着 fixtures/app 里的演示页跑。
 * 你的真实用例放 tests/ 下，和这个文件同级即可；演示页可以整个删掉。
 *
 * 每个用例标题都是一句"验什么"：读标题就知道挂的时候意味着什么。
 */

test.describe('任务列表', () => {
  test('列表首屏加载出第一页任务 @smoke', async ({ page }) => {
    const list = new TaskListPage(page);
    await list.open();

    // 断言"外部可观测"的东西：行数、首行内容、分页文案
    await expect(page.getByRole('row')).toHaveCount(4); // 表头 + 3 行
    await expect(list.row('登录页改版验收')).toBeVisible();
    await expect(list.pageLabel).toHaveText('第 1 / 2 页');
  });

  test('搜索只保留匹配的行，并重置到第一页', async ({ page }) => {
    const list = new TaskListPage(page);
    await list.open();

    await list.search('对账单');

    await expect(page.getByRole('row')).toHaveCount(2); // 表头 + 1 行
    await expect(list.row('对账单核对')).toBeVisible();
    await expect(list.row('月度报表复核')).toHaveCount(0);
    await expect(list.pageLabel).toHaveText('第 1 / 1 页');
  });

  test('搜索无结果时给出空态提示', async ({ page }) => {
    const list = new TaskListPage(page);
    await list.open();

    await list.search('这个标题不存在-zz');

    await expect(list.emptyHint).toBeVisible();
    await expect(list.row('对账单核对')).toHaveCount(0);
  });

  test('翻页后表格内容变化，最后一页禁用下一页', async ({ page }) => {
    const list = new TaskListPage(page);
    await list.open();

    await list.nextButton.click();

    await expect(list.pageLabel).toHaveText('第 2 / 2 页');
    await expect(list.row('对账单核对')).toBeVisible();
    await expect(list.row('登录页改版验收')).toHaveCount(0);
    await expect(list.nextButton).toBeDisabled();
  });
});

test.describe('新建任务', () => {
  test('标题为空时拦截提交并给出提示', async ({ page }) => {
    const list = new TaskListPage(page);
    await list.open();
    await list.openCreateForm();

    await page.getByRole('button', { name: '保存' }).click();

    await expect(page.getByRole('alert')).toHaveText('标题不能为空');
    await expect(page).toHaveURL(/form\.html$/); // 没跳走 = 真的拦住了
  });

  test('保存成功后回到列表并能查到新任务 @smoke', async ({ page }) => {
    const title = uniqueName('任务');
    const list = new TaskListPage(page);
    await list.open();
    await list.openCreateForm();

    await page.getByLabel('标题').fill(title);
    await page.getByLabel('状态').selectOption('进行中');
    await page.getByRole('button', { name: '保存' }).click();

    await expect(page).toHaveURL(/list\.html$/);
    const row = list.row(title);
    await expect(row).toBeVisible();
    await expect(row.getByRole('cell').nth(1)).toHaveText('进行中');
  });
});
