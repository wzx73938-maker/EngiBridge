import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SCREENS_DIR = path.resolve(__dirname, '../../docs/screens');

async function assertNoHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(() => {
    const doc = document.documentElement;
    return doc.scrollWidth > doc.clientWidth;
  });
  expect(overflow).toBe(false);
}

for (const vp of [
  { name: '1180', width: 1180, height: 760 },
  { name: '960', width: 960, height: 640 },
]) {
  test(`@visual full mock conversion journey at ${vp.width}x${vp.height}`, async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });
    page.on('pageerror', (err) => {
      consoleErrors.push(err.message);
    });

    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: '拖入工程文件' })).toBeVisible();
    await expect(page.getByText(/引擎 \d+\/\d+ 可用/)).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // 1. Idle state screenshot
    await page.screenshot({
      path: path.join(SCREENS_DIR, `P1-10-idle-${vp.name}.png`),
    });

    // 2. Dragging feedback state
    await page.evaluate(() => {
      const ev = new DragEvent('dragenter', { bubbles: true, cancelable: true });
      window.dispatchEvent(ev);
    });
    await expect(page.getByRole('heading', { name: '松开以识别' })).toBeVisible();
    if (vp.name === '1180') {
      await page.screenshot({
        path: path.join(SCREENS_DIR, `P1-10-dragging-${vp.name}.png`),
      });
    }
    await page.keyboard.press('Escape');
    await expect(page.getByRole('heading', { name: '拖入工程文件' })).toBeVisible();

    // 3. Pick SolidWorks sample -> Ready state with multi-hop routes & Chinese loss_note
    await page.getByRole('button', { name: /涡轮壳体零件/ }).click();
    await expect(page.getByRole('heading', { name: '选择目标格式' })).toBeVisible();
    await expect(page.getByText('SLDPRT').first()).toBeVisible();

    // Hover GLB tile to preview multi-hop SLDPRT -> STEP -> GLB + Chinese loss_note
    const glbTile = page.getByRole('button', { name: /GLB.*glTF Binary/i });
    const dwgTile = page.getByRole('button', { name: /DWG.*AutoCAD DWG/i });
    await expect(dwgTile).toBeVisible();
    await glbTile.hover();
    await page.waitForTimeout(420);
    await expect(page.getByLabel('转换路径预览')).toContainText('SLDPRT');
    await expect(page.getByLabel('转换路径预览')).toContainText('STEP');
    await expect(page.getByLabel('转换路径预览')).toContainText('GLB');
    await expect(page.getByLabel('转换路径预览')).toContainText('离散为三角面片');
    await assertNoHorizontalOverflow(page);

    await page.screenshot({
      path: path.join(SCREENS_DIR, `P1-10-ready-${vp.name}.png`),
    });

    // 4. Category filter via segmented control & hotkey
    await page.getByRole('radio', { name: /网格/ }).click();
    await expect(glbTile).toBeVisible();
    await page.keyboard.press('1');

    // 5. Start conversion -> Converting state -> Done state
    await glbTile.click();
    await expect(page.getByRole('heading', { name: /正在转换为 GLB/ })).toBeVisible();
    await expect(page.getByRole('progressbar', { name: '转换进度' })).toBeVisible();
    if (vp.name === '1180') {
      await page.screenshot({
        path: path.join(SCREENS_DIR, `P1-10-converting-${vp.name}.png`),
      });
    }

    await expect(page.getByRole('heading', { name: '转换完成，已保存至桌面' })).toBeVisible({
      timeout: 5000,
    });
    await expect(page.getByText('turbine_housing_rev04.glb', { exact: true })).toBeVisible();
    await assertNoHorizontalOverflow(page);

    await page.screenshot({
      path: path.join(SCREENS_DIR, `P1-10-done-${vp.name}.png`),
    });

    // Click reveal button
    await page.getByRole('button', { name: /打开所在位置/ }).click();
    await expect(page.getByText('已定位到输出文件')).toBeVisible();

    // 6. Open Engine Drawer via status bar & screenshot (1180 only)
    if (vp.name === '1180') {
      await page.getByRole('button', { name: /引擎 \d+\/\d+ 可用/ }).click();
      await expect(page.getByRole('dialog', { name: '本机转换引擎' })).toBeVisible();
      await page.screenshot({
        path: path.join(SCREENS_DIR, `P1-10-engines-${vp.name}.png`),
      });
      await page.keyboard.press('Escape');

      // 7. Error state via unrecognized file drop
      await page.getByRole('button', { name: '再转一个' }).click();
      await expect(page.getByRole('heading', { name: '拖入工程文件' })).toBeVisible();
      await page.evaluate(() => {
        const dt = new DataTransfer();
        dt.items.add(new File(['bad'], 'unknown_cad.xyz'));
        window.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
      });
      await expect(page.getByText(/无法识别文件/)).toBeVisible();
      await page.screenshot({
        path: path.join(SCREENS_DIR, `P1-10-error-${vp.name}.png`),
      });
    }

    expect(consoleErrors).toEqual([]);
  });
}
