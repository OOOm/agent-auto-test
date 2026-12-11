import { type Locator, type Page, expect } from '@playwright/test';

/**
 * 页面对象（POM）示例。只在"同一页面被 3 个以上用例操作"时才抽，
 * 否则直接在用例里写 locator 更短、更好读。
 *
 * 注意：POM 里只放 locator 和动作，不放断言。
 * 断言留在用例里，看用例标题就知道验了什么。
 */
export class TaskListPage {
  readonly heading: Locator;
  readonly keywordInput: Locator;
  readonly createButton: Locator;
  readonly nextButton: Locator;
  readonly pageLabel: Locator;
  readonly emptyHint: Locator;

  constructor(private readonly page: Page) {
    this.heading = page.getByRole('heading', { name: '任务列表' });
    this.keywordInput = page.getByLabel('搜索任务');
    this.createButton = page.getByRole('button', { name: '新建任务' });
    this.nextButton = page.getByRole('button', { name: '下一页' });
    this.pageLabel = page.locator('#pageno');
    this.emptyHint = page.getByText('没有匹配的任务');
  }

  async open(): Promise<void> {
    await this.page.goto('/list.html');
    await expect(this.heading).toBeVisible();
  }

  /** 按标题定位一行，比 nth(i) 稳：行顺序变了也不会错位。 */
  row(title: string): Locator {
    return this.page.getByRole('row').filter({ hasText: title });
  }

  async search(keyword: string): Promise<void> {
    await this.keywordInput.fill(keyword);
  }

  async openCreateForm(): Promise<void> {
    await this.createButton.click();
    await expect(this.page).toHaveURL(/form\.html$/);
  }
}
