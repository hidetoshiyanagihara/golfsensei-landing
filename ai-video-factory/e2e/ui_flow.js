const { chromium } = require('playwright');
const S = process.env.SHOTS_DIR || './e2e-shots/';
require('fs').mkdirSync(S, { recursive: true });
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  const B = 'http://localhost:3200'; globalThis.__page = page;
  const step = (s) => console.log('▶', s);

  step('signup');
  await page.goto(B + '/login');
  await page.getByText('アカウントを作成する').click();
  await page.fill('input[type=email]', 'owner@example.com');
  await page.fill('input[type=password]', 'password123');
  await page.getByPlaceholder('例：自社メディア事業部').fill('自社AIメディア');
  await page.getByRole('button', { name: '登録してはじめる' }).click();
  await page.waitForURL(B + '/');
  await page.getByText('今月の総再生数').waitFor();
  await page.screenshot({ path: S + '01_dashboard_empty.png' });

  step('account');
  await page.goto(B + '/accounts');
  const form = page.locator('form');
  await form.locator('label:has-text("アカウント名") input').fill('AI仕事術ラボ');
  await form.locator('label:has-text("ユーザー名") input').fill('ai_shigoto_lab');
  await form.locator('label:has-text("ジャンル") input').fill('AI活用');
  await form.locator('label:has-text("ターゲット") input').fill('20〜40代の会社員');
  await page.getByRole('button', { name: '追加' }).click();
  await page.getByText('@ai_shigoto_lab').waitFor();

  step('generate idea');
  await page.goto(B + '/ideas');
  await page.locator('label:has-text("アカウント") select').selectOption({ label: 'AI仕事術ラボ' });
  await page.locator('label:has-text("生成する案の数") input').fill('1');
  await page.getByRole('button', { name: '企画を生成' }).click();
  await page.getByText('1件生成').waitFor({ timeout: 60000 });
  await page.getByRole('button', { name: '採用', exact: true }).first().click();
  await page.getByRole('button', { name: '台本を生成' }).first().click();
  await page.getByText(/台本あり/).waitFor({ timeout: 60000 });
  await page.getByRole('button', { name: '詳細' }).first().click();
  await page.screenshot({ path: S + '02_ideas.png', fullPage: true });

  step('produce');
  await page.getByText('動画制作へ →').click();
  await page.waitForURL(/\/studio/);
  await page.getByText('見積もり').waitFor();
  await page.getByRole('button', { name: '動画を生成' }).click();
  await page.getByText(/生成中|待機中|編集中/).first().waitFor({ timeout: 20000 });
  await page.screenshot({ path: S + '03_studio_progress.png' });
  await page.getByText('プレビュー →').waitFor({ timeout: 300000 });
  await page.getByText('承認待ち').first().waitFor({ timeout: 60000 });
  await page.screenshot({ path: S + '04_studio_done.png' });

  step('preview & play');
  await page.getByText('プレビュー →').click();
  await page.waitForURL(/\/videos\//);
  const video = page.locator('video');
  await video.waitFor();
  const playable = await video.evaluate(async (v) => {
    v.muted = true;
    await v.play();
    await new Promise(r => setTimeout(r, 1500));
    return { duration: v.duration, currentTime: v.currentTime, w: v.videoWidth, h: v.videoHeight, paused: v.paused };
  });
  console.log('video:', JSON.stringify(playable));
  if (!(playable.duration > 10 && playable.currentTime > 0.5 && playable.w === 1080 && playable.h === 1920)) throw new Error('video did not play');
  await video.evaluate(v => { v.pause(); v.currentTime = 2; });
  await page.waitForTimeout(500);
  await page.screenshot({ path: S + '05_preview.png', fullPage: true });

  step('approve (blocked until all checks)');
  const approveBtn = page.getByRole('button', { name: '承認', exact: true });
  if (!(await approveBtn.isDisabled())) throw new Error('approve should be disabled before checks');
  for (const cb of await page.locator('input[type=checkbox]').all()) await cb.check();
  await approveBtn.click();
  await page.getByText('承認済みです').waitFor();
  await page.getByRole('button', { name: '投稿予約に追加' }).click();
  await page.getByText('投稿管理で確認').waitFor();

  step('posts');
  await page.goto(B + '/posts');
  await page.getByRole('button', { name: '投稿用データを準備' }).click();
  await page.getByText('投稿完了チェック').waitFor();
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: '動画とテキストをダウンロード' }).click()]);
  console.log('download:', dl.suggestedFilename());
  await page.screenshot({ path: S + '06_posts.png', fullPage: true });
  await page.getByPlaceholder(/tiktok.com/).fill('https://www.tiktok.com/@ai_shigoto_lab/video/7441234567890123456');
  await page.getByRole('button', { name: '投稿完了を記録' }).click();
  await page.getByText('公開確認済み').first().waitFor();

  step('analytics');
  await page.goto(B + '/analytics');
  const set = async (l, v) => page.locator(`label:has-text("${l}") input`).first().fill(v);
  await set('再生数', '1250'); await set('いいね', '80'); await set('保存数', '40'); await set('フォロワー増加', '12');
  await set('平均視聴時間', '11.2'); await set('視聴完了率', '31');
  await page.getByRole('button', { name: '登録' }).click();
  await page.getByText('1本').first().waitFor();
  await page.getByRole('button', { name: '分析する' }).click();
  await page.getByText('実測データが不足').first().waitFor();
  await page.screenshot({ path: S + '07_analytics.png', fullPage: true });

  step('revenue');
  await page.goto(B + '/revenue');
  await page.locator('form').first().locator('label:has-text("金額") input').fill('1200');
  await page.locator('form').first().getByRole('button', { name: '記録' }).click();
  await page.getByText('確定にする').waitFor();
  await page.screenshot({ path: S + '08_revenue.png', fullPage: true });

  step('settings & dashboard');
  await page.goto(B + '/settings');
  await page.getByText('接続状況').waitFor();
  await page.screenshot({ path: S + '09_settings.png', fullPage: true });
  await page.goto(B + '/');
  await page.getByText('1,250').first().waitFor();
  await page.screenshot({ path: S + '10_dashboard.png', fullPage: true });

  step('mobile');
  const m = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await m.goto(B + '/login');
  await m.evaluate((t) => localStorage.setItem('avf_token', t), await page.evaluate(() => localStorage.getItem('avf_token')));
  await m.goto(B + '/');
  await m.getByText('今月の総再生数').waitFor();
  const overflow = await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  console.log('mobile horizontal overflow:', overflow);
  await m.screenshot({ path: S + '11_mobile.png', fullPage: false });

  console.log('ERRORS:', errors.length ? errors.join('\n') : 'none');
  await browser.close();
})().catch(async e => { console.error('E2E FAILED:', e.message.slice(0, 700)); try { await globalThis.__page.screenshot({ path: S + 'fail.png' }); } catch {} process.exit(1); });
