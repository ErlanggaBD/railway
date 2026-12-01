'use strict';

const { app, BrowserWindow, Menu, dialog, shell } = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const APP_NAME = 'Railway Crossing AI';
const HEALTH_TIMEOUT_MS = 180000;
const isWindows = process.platform === 'win32';

// ---------------------------------------------------------------------------
// Folder data. Samakan dengan app/paths.py supaya data, model, dan log berada
// di satu tempat yang bisa ditulis user.
// ---------------------------------------------------------------------------
function dataRoot() {
  if (isWindows) {
    return path.join(process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming'), 'RailwayCrossingAI');
  }
  return path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local', 'share'), 'railway-crossing-ai');
}

const DATA_DIR = dataRoot();
const LOG_DIR = path.join(DATA_DIR, 'logs');
fs.mkdirSync(LOG_DIR, { recursive: true });
try {
  app.setPath('userData', DATA_DIR);
} catch {
  // Kalau gagal, Electron tetap memakai path default.
}

const backendLog = path.join(LOG_DIR, 'backend.log');
const electronLog = path.join(LOG_DIR, 'electron.log');

function logLine(file, text) {
  const line = `[${new Date().toISOString()}] ${String(text).replace(/\s+$/u, '')}\n`;
  try {
    fs.appendFileSync(file, line, 'utf8');
  } catch {
    // Log tidak boleh menghentikan aplikasi.
  }
}

function rotateLog(file) {
  try {
    if (fs.existsSync(file) && fs.statSync(file).size > 2 * 1024 * 1024) {
      fs.renameSync(file, `${file}.1`);
    }
  } catch {
    // Abaikan.
  }
}

rotateLog(backendLog);
rotateLog(electronLog);

let mainWindow = null;
let splashWindow = null;
let backend = null;
let quitting = false;
let backendExitReason = null;

// ---------------------------------------------------------------------------
// Path runtime dan backend
// ---------------------------------------------------------------------------
const projectRoot = path.join(__dirname, '..');
const packaged = app.isPackaged;
const backendDir = packaged ? path.join(process.resourcesPath, 'backend') : projectRoot;
const runtimeDir = packaged ? path.join(process.resourcesPath, 'runtime') : path.join(projectRoot, 'runtime');
const pythonExe = isWindows
  ? path.join(runtimeDir, 'python.exe')
  : path.join(runtimeDir, 'bin', 'python3');

function resolvePython() {
  if (fs.existsSync(pythonExe)) {
    return { command: pythonExe, runtime: true };
  }
  if (!packaged) {
    const dev = process.env.RAILWAY_PYTHON || (isWindows ? 'python' : 'python3');
    return { command: dev, runtime: false };
  }
  return null;
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

function checkHealth(port) {
  return new Promise((resolve) => {
    const request = http.get(
      { host: '127.0.0.1', port, path: '/api/health', timeout: 1200 },
      (response) => {
        response.resume();
        resolve(response.statusCode === 200);
      },
    );
    request.on('timeout', () => {
      request.destroy();
      resolve(false);
    });
    request.on('error', () => resolve(false));
  });
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForBackend(port) {
  const deadline = Date.now() + HEALTH_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (backendExitReason) return false;
    if (await checkHealth(port)) return true;
    await sleep(400);
  }
  return false;
}

function logTail(file, lines = 30) {
  try {
    const isi = fs.readFileSync(file, 'utf8').trim().split('\n');
    return isi.slice(-lines).join('\n');
  } catch {
    return '(log belum tersedia)';
  }
}

function fail(message) {
  const detail = [
    message,
    '',
    `Log backend: ${backendLog}`,
    `Log Electron: ${electronLog}`,
    '',
    logTail(backendLog),
  ].join('\n');
  logLine(electronLog, `FATAL: ${message}`);
  dialog.showErrorBox(`${APP_NAME} gagal dijalankan`, detail);
  quitting = true;
  app.quit();
}

function startBackend(port) {
  const resolved = resolvePython();
  if (!resolved) {
    fail(`Runtime Python tidak ditemukan di:\n${pythonExe}\n\nInstalasi tidak lengkap. Jalankan ulang installer.`);
    return null;
  }

  logLine(electronLog, `Mulai backend: ${resolved.command}`);

  const env = {
    ...process.env,
    PYTHONUNBUFFERED: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONIOENCODING: 'utf-8',
    RAILWAY_DESKTOP: '1',
    YOLO_CONFIG_DIR: DATA_DIR,
    YOLO_VERBOSE: 'false',
  };

  // Hanya mode terpaket yang memakai folder bundle read-only. Mode pengembangan
  // tetap memakai folder proyek seperti python main.py biasa.
  if (resolved.runtime) {
    env.RAILWAY_BUNDLE_DIR = backendDir;
  }

  const args = [path.join(backendDir, 'desktop_main.py'), '--no-window', '--port', String(port)];
  const child = spawn(resolved.command, args, {
    cwd: backendDir,
    env,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  child.stdout.on('data', (data) => logLine(backendLog, data));
  child.stderr.on('data', (data) => logLine(backendLog, data));

  child.on('error', (error) => {
    logLine(backendLog, `spawn error: ${error.message}`);
    backendExitReason = error.message;
  });

  child.on('exit', (code, signal) => {
    backendExitReason = `Backend berhenti (code=${code}, signal=${signal}).`;
    logLine(electronLog, backendExitReason);
    if (!quitting && mainWindow && !mainWindow.isDestroyed()) {
      fail(`Backend berhenti tak terduga.\n${backendExitReason}`);
    }
  });

  return child;
}

function stopBackend() {
  if (!backend || backend.killed) return;
  const pid = backend.pid;
  try {
    if (isWindows) {
      spawnSync('taskkill', ['/pid', String(pid), '/t', '/f'], { windowsHide: true });
    } else {
      backend.kill('SIGTERM');
      setTimeout(() => {
        try {
          if (!backend.killed) backend.kill('SIGKILL');
        } catch {
          // Sudah berhenti.
        }
      }, 3000).unref();
    }
  } catch (error) {
    logLine(electronLog, `Gagal menghentikan backend: ${error.message}`);
  }
  backend = null;
}

function createSplash() {
  splashWindow = new BrowserWindow({
    width: 480,
    height: 320,
    frame: false,
    resizable: false,
    show: true,
    backgroundColor: '#071a2e',
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  splashWindow.loadFile(path.join(__dirname, 'splash.html'));
}

function createMainWindow(url) {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 700,
    show: false,
    backgroundColor: '#071426',
    autoHideMenuBar: true,
    title: APP_NAME,
    icon: path.join(__dirname, '..', 'desktop-assets', 'icon.png'),
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.webContents.setWindowOpenHandler(({ url: target }) => {
    if (/^https?:/u.test(target)) void shell.openExternal(target);
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, target) => {
    if (!target.startsWith(url)) {
      event.preventDefault();
      if (/^https?:/u.test(target)) void shell.openExternal(target);
    }
  });
  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  mainWindow.loadURL(url);

  if (process.env.RAILWAY_DEVTOOLS === '1') {
    mainWindow.webContents.openDevTools({ mode: 'detach' });
  }
}

async function boot() {
  Menu.setApplicationMenu(null);
  createSplash();

  let port;
  try {
    port = await freePort();
  } catch (error) {
    fail(`Tidak bisa memilih port loopback: ${error.message}`);
    return;
  }

  backend = startBackend(port);
  if (!backend) return;

  const ready = await waitForBackend(port);
  if (!ready) {
    const sebab = backendExitReason || 'Batas waktu menunggu server habis.';
    fail(`Server lokal tidak siap.\n${sebab}`);
    return;
  }

  const url = `http://127.0.0.1:${port}/`;
  logLine(electronLog, `Backend siap: ${url}`);
  createMainWindow(url);

  if (splashWindow && !splashWindow.isDestroyed()) {
    splashWindow.close();
    splashWindow = null;
  }
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(boot).catch((error) => fail(error.stack || error.message));

  app.on('activate', () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.show();
  });
}

app.on('before-quit', () => {
  quitting = true;
  stopBackend();
});

app.on('window-all-closed', () => {
  quitting = true;
  stopBackend();
  if (process.platform !== 'darwin') app.quit();
});

process.on('exit', stopBackend);
