const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const boardUrl = pathToFileURL(path.join(__dirname, 'index.html')).href;
const edge = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

async function main() {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'guildvpn-design-edge-'));
  const browser = spawn(edge, ['--headless', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-background-networking', '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
    `--user-data-dir=${profile}`, 'about:blank'], { stdio: 'ignore', windowsHide: true });
  let connection;
  let send;
  try {
    let port;
    for (let i = 0; i < 80; i++) {
      try { port = fs.readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').trim().split(/\r?\n/)[0]; } catch { }
      if (port) break;
      await sleep(100);
    }
    assert.ok(port, 'Edge started');
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    connection = new WebSocket(targets.find(target => target.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      connection.addEventListener('open', resolve, { once: true });
      connection.addEventListener('error', reject, { once: true });
    });
    const pending = new Map();
    const errors = [];
    let sequence = 0;
    connection.addEventListener('message', event => {
      const message = JSON.parse(event.data);
      if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.text);
      if (!pending.has(message.id)) return;
      const { resolve, reject, timer } = pending.get(message.id);
      clearTimeout(timer);
      pending.delete(message.id);
      if (message.error) reject(new Error(message.error.message));
      else resolve(message.result);
    });
    send = (method, params = {}) => new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, { resolve, reject, timer: setTimeout(() => reject(new Error(`Timeout: ${method}`)), 8000).unref() });
      connection.send(JSON.stringify({ id, method, params }));
    });
    async function evaluate(expression) {
      const reply = await send('Runtime.evaluate', { expression, returnByValue: true });
      assert.equal(reply.exceptionDetails, undefined, JSON.stringify(reply.exceptionDetails));
      return reply.result.value;
    }
    const resize = (width, height) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
    const screenshot = async (filename, clip) => {
      await sleep(180);
      const image = await send('Page.captureScreenshot', { format: 'png', ...(clip ? { clip, captureBeyondViewport: true } : {}) });
      fs.writeFileSync(path.join(__dirname, filename), Buffer.from(image.data, 'base64'));
    };

    await send('Page.enable');
    await send('Runtime.enable');
    await resize(1280, 1020);
    await send('Page.navigate', { url: boardUrl });
    for (let i = 0; i < 60 && !(await evaluate('document.querySelectorAll(".phone").length === 3')); i++) await sleep(80);
    assert.equal(await evaluate('document.querySelectorAll(".sample:not([hidden])").length'), 3);
    assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true);
    await screenshot('comparison.png');

    for (const [key, title] of [['a', 'Сводка'], ['b', 'Фокус'], ['c', 'Активность']]) {
      await resize(390, 870);
      await evaluate(`selectView(${JSON.stringify(key)})`);
      assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true, `Mobile view: ${title}`);
      assert.equal(await evaluate('document.querySelectorAll(".sample:not([hidden])").length'), 1);
      const bounds = await evaluate(`(() => { const r = document.querySelector('[data-key="${key}"] .phone').getBoundingClientRect(); return {x:r.x,y:r.y+scrollY,width:r.width,height:r.height,scale:1}; })()`);
      await screenshot(`variant-${key}.png`, bounds);
      await evaluate(`(() => {
        const host = document.querySelector('[data-key="${key}"]');
        const tap = action => host.querySelector('[data-action="'+action+'"]').click();
        tap('tab:devices'); tap('create');
        const form = host.querySelector('.sheet');
        form.elements.owner.value = 'Тест'; form.elements.name.value = 'Проверка'; form.requestSubmit();
      })()`);
      assert.equal(await evaluate(`demos.${key}.vpn[0].name`), 'Проверка');
      await evaluate(`(() => {
        const host = document.querySelector('[data-key="${key}"]');
        const id = demos.${key}.vpn[0].id;
        host.querySelector('[data-action="confirm:revoke:'+id+'"]').click();
        host.querySelector('.sheet').requestSubmit();
      })()`);
      assert.equal(await evaluate(`demos.${key}.vpn[0].state`), 'revoked');
      await evaluate(`document.querySelector('[data-key="${key}"] .nav [data-action="tab:diagnostics"]').click()`);
      assert.equal(await evaluate(`document.querySelector('[data-key="${key}"] .phone-content').textContent.includes('SERVFAIL')`), true);
      await resize(320, 720);
      await evaluate(`navigate('${key}', 'devices', 'phone')`);
      assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true, `Small mobile device view: ${title}`);
    }
    await resize(1280, 1020);
    await evaluate(`document.getElementById('reset').click(); selectView('all');
      for (const key of ['a','b','c']) navigate(key,'devices','phone'); window.scrollTo(0,0);`);
    await screenshot('device-comparison.png');
    assert.deepEqual(errors, []);
    console.log('PASS: 3 variants, 390px mobile layout, creation, confirmed revocation, DNS, visual comparisons.');
  } finally {
    if (send) { try { await send('Browser.close'); } catch { } }
    if (connection) connection.close();
    if (browser.exitCode === null) browser.kill();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
