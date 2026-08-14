/**
 * 阅读位置管理器 - 完整版
 * 支持多文件类型、混合存储（IndexedDB + 后端API）
 * @version 1.0.0
 */

(function(global) {
    'use strict';

    // ==================== 配置 ====================
    const CONFIG = {
        DB_NAME: 'ReadingProgressDB',
        DB_VERSION: 1,
        STORE_NAME: 'progress',
        SAVE_THROTTLE: 200,           // 滚动保存节流（ms）
        SAVE_INTERVAL: 5000,          // 定时保存间隔（ms）
        SYNC_INTERVAL: 30000,         // 同步间隔（ms）
        MAX_LOCAL_AGE: 30 * 24 * 60 * 60 * 1000,  // 本地数据保留30天
        API_BASE_URL: '/api/reading-progress',
    };

    // ==================== IndexedDB 存储 ====================
    class LocalDatabase {
        constructor() {
            this.db = null;
        }

        async init() {
            if (this.db) return;

            return new Promise((resolve, reject) => {
                const request = indexedDB.open(CONFIG.DB_NAME, CONFIG.DB_VERSION);

                request.onerror = () => reject(request.error);
                request.onsuccess = () => {
                    this.db = request.result;
                    resolve();
                };

                request.onupgradeneeded = (event) => {
                    const db = event.target.result;
                    const store = db.createObjectStore(CONFIG.STORE_NAME, {
                        keyPath: 'id'
                    });
                    store.createIndex('userId', 'userId', { unique: false });
                    store.createIndex('docId', 'docId', { unique: false });
                    store.createIndex('lastReadAt', 'stats.lastReadAt', { unique: false });
                    store.createIndex('syncStatus', 'sync.syncStatus', { unique: false });
                };
            });
        }

        async save(progress) {
            await this.init();
            return new Promise((resolve, reject) => {
                const transaction = this.db.transaction([CONFIG.STORE_NAME], 'readwrite');
                const store = transaction.objectStore(CONFIG.STORE_NAME);
                const request = store.put(progress);
                request.onsuccess = () => resolve();
                request.onerror = () => reject(request.error);
            });
        }

        async get(docId) {
            await this.init();
            const userId = this.getUserId();
            const id = `${userId}_${docId}`;

            return new Promise((resolve, reject) => {
                const transaction = this.db.transaction([CONFIG.STORE_NAME], 'readonly');
                const store = transaction.objectStore(CONFIG.STORE_NAME);
                const request = store.get(id);
                request.onsuccess = () => resolve(request.result || null);
                request.onerror = () => reject(request.error);
            });
        }

        async getRecent(limit = 10) {
            await this.init();
            return new Promise((resolve, reject) => {
                const transaction = this.db.transaction([CONFIG.STORE_NAME], 'readonly');
                const store = transaction.objectStore(CONFIG.STORE_NAME);
                const index = store.index('lastReadAt');

                const results = [];
                const request = index.openCursor(null, 'prev');

                request.onsuccess = () => {
                    const cursor = request.result;
                    if (cursor && results.length < limit) {
                        results.push(cursor.value);
                        cursor.continue();
                    } else {
                        resolve(results);
                    }
                };
                request.onerror = () => reject(request.error);
            });
        }

        async getUnsynced() {
            await this.init();
            return new Promise((resolve, reject) => {
                const transaction = this.db.transaction([CONFIG.STORE_NAME], 'readonly');
                const store = transaction.objectStore(CONFIG.STORE_NAME);
                const index = store.index('syncStatus');

                const results = [];
                const request = index.openCursor('pending');

                request.onsuccess = () => {
                    const cursor = request.result;
                    if (cursor) {
                        results.push(cursor.value);
                        cursor.continue();
                    } else {
                        resolve(results);
                    }
                };
                request.onerror = () => reject(request.error);
            });
        }

        getUserId() {
            return localStorage.getItem('user_id') || 'anonymous';
        }
    }

    // ==================== 同步队列 ====================
    class SyncQueue {
        constructor(db) {
            this.db = db;
            this.queue = [];
            this.isSyncing = false;
            this.retryCount = 0;
            this.MAX_RETRY = 3;

            this.restoreQueue();
            setInterval(() => this.processQueue(), CONFIG.SYNC_INTERVAL);
            window.addEventListener('online', () => this.processQueue());
        }

        enqueue(progress) {
            const existingIndex = this.queue.findIndex(p => p.docId === progress.docId);
            if (existingIndex >= 0) {
                this.queue[existingIndex] = progress;
            } else {
                this.queue.push(progress);
            }

            if (navigator.onLine) {
                this.processQueue();
            }
        }

        async processQueue() {
            if (this.isSyncing || this.queue.length === 0) return;
            if (!navigator.onLine) return;

            this.isSyncing = true;

            try {
                const batch = this.queue.splice(0, 10);
                const response = await fetch(`${CONFIG.API_BASE_URL}/batch`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-Requested-With': 'XMLHttpRequest'
                    },
                    body: JSON.stringify({ progress: batch })
                });

                if (response.ok) {
                    for (const item of batch) {
                        item.sync.syncStatus = 'synced';
                        item.sync.serverVersion = item.sync.localVersion;
                        item.sync.lastSyncAt = Date.now();
                        await this.db.save(item);
                    }
                    this.retryCount = 0;

                    if (this.queue.length > 0) {
                        setTimeout(() => this.processQueue(), 100);
                    }
                } else {
                    throw new Error(`Sync failed: ${response.status}`);
                }
            } catch (error) {
                console.error('Sync error:', error);
                if (this.retryCount < this.MAX_RETRY) {
                    this.retryCount++;
                    setTimeout(() => this.processQueue(), 5000 * this.retryCount);
                }
            } finally {
                this.isSyncing = false;
            }
        }

        async restoreQueue() {
            try {
                const unsynced = await this.db.getUnsynced();
                this.queue.push(...unsynced);
            } catch (e) {
                console.error('Restore queue failed:', e);
            }
        }
    }

    // ==================== 阅读管理器 ====================
    class ReadingManager {
        constructor() {
            this.db = new LocalDatabase();
            this.syncQueue = new SyncQueue(this.db);
            this.currentTracker = null;
        }

        static getInstance() {
            if (!ReadingManager.instance) {
                ReadingManager.instance = new ReadingManager();
            }
            return ReadingManager.instance;
        }

        async trackDocument(docInfo) {
            this.currentTracker = this.createTracker(docInfo);
            await this.currentTracker.init();
        }

        stopTracking() {
            if (this.currentTracker) {
                this.currentTracker.destroy();
                this.currentTracker = null;
            }
        }

        createTracker(docInfo) {
            switch (docInfo.type) {
                case 'html':
                case 'markdown':
                    return new HTMLTracker(docInfo, this.db, this.syncQueue);
                default:
                    return new HTMLTracker(docInfo, this.db, this.syncQueue);
            }
        }

        async getRecentReads(limit = 10) {
            return this.db.getRecent(limit);
        }

        async forceSave() {
            if (this.currentTracker) {
                await this.currentTracker.forceSave();
            }
        }
    }

    // ==================== HTML 追踪器 ====================
    class HTMLTracker {
        constructor(docInfo, db, syncQueue) {
            this.docInfo = docInfo;
            this.db = db;
            this.syncQueue = syncQueue;
            this.lastPosition = null;
            this.readStartTime = Date.now();
            this.isActive = false;
            this.scrollHandler = null;
            this.visibilityHandler = null;
            this.saveTimer = null;
        }

        async init() {
            this.isActive = true;
            await this.restorePosition();
            this.startListening();
        }

        destroy() {
            this.isActive = false;
            this.stopListening();
            this.savePosition();
        }

        async restorePosition() {
            const saved = await this.db.get(this.docInfo.id);
            if (!saved) {
                this.showWelcomeTip();
                return;
            }

            const shouldRestore = await this.showRestoreDialog(saved);
            if (shouldRestore) {
                this.scrollToPosition(saved.position);
            }
        }

        getCurrentPosition() {
            const scrollTop = window.pageYOffset || document.documentElement.scrollTop;
            const docHeight = document.documentElement.scrollHeight - document.documentElement.clientHeight;
            const percent = docHeight > 0 ? parseFloat((scrollTop / docHeight * 100).toFixed(2)) : 0;
            const heading = this.getCurrentHeading();

            return {
                scrollTop,
                percent,
                elementId: heading?.id || null,
                headingText: heading?.text || null,
                timestamp: Date.now()
            };
        }

        getCurrentHeading() {
            const headings = document.querySelectorAll('h1, h2, h3');
            const scrollTop = window.pageYOffset;

            for (let i = headings.length - 1; i >= 0; i--) {
                if (headings[i].offsetTop <= scrollTop + 100) {
                    return {
                        id: headings[i].id || '',
                        text: headings[i].textContent?.trim() || ''
                    };
                }
            }
            return null;
        }

        startListening() {
            this.scrollHandler = this.throttle(() => {
                this.scheduleSave();
            }, CONFIG.SAVE_THROTTLE);

            window.addEventListener('scroll', this.scrollHandler);

            this.visibilityHandler = () => {
                if (document.hidden) {
                    this.savePosition();
                }
            };
            document.addEventListener('visibilitychange', this.visibilityHandler);

            this.saveTimer = setInterval(() => {
                this.savePosition();
            }, CONFIG.SAVE_INTERVAL);

            window.addEventListener('beforeunload', () => this.savePosition());
        }

        stopListening() {
            if (this.scrollHandler) {
                window.removeEventListener('scroll', this.scrollHandler);
            }
            if (this.visibilityHandler) {
                document.removeEventListener('visibilitychange', this.visibilityHandler);
            }
            if (this.saveTimer) {
                clearInterval(this.saveTimer);
            }
        }

        async savePosition() {
            if (!this.isActive) return;

            const position = this.getCurrentPosition();
            const userId = localStorage.getItem('user_id') || 'anonymous';

            const progress = {
                id: `${userId}_${this.docInfo.id}`,
                userId: userId,
                docId: this.docInfo.id,
                docType: this.docInfo.type,
                docPath: this.docInfo.path,
                docTitle: this.docInfo.title,
                position: position,
                stats: {
                    totalReadTime: Math.floor((Date.now() - this.readStartTime) / 1000),
                    lastReadAt: Date.now(),
                    readCount: 1
                },
                meta: {
                    deviceType: this.detectDeviceType(),
                    browserInfo: navigator.userAgent,
                    screenSize: `${window.screen.width}x${window.screen.height}`,
                    createdAt: Date.now(),
                    updatedAt: Date.now()
                },
                sync: {
                    localVersion: Date.now(),
                    serverVersion: 0,
                    syncStatus: 'pending'
                }
            };

            await this.db.save(progress);
            this.syncQueue.enqueue(progress);
            this.lastPosition = progress;
        }

        async forceSave() {
            await this.savePosition();
        }

        scrollToPosition(position) {
            if (position.elementId) {
                const element = document.getElementById(position.elementId);
                if (element) {
                    element.scrollIntoView({ behavior: 'smooth', block: 'start' });
                    return;
                }
            }

            if (position.scrollTop) {
                window.scrollTo({
                    top: position.scrollTop,
                    behavior: 'smooth'
                });
            }
        }

        async showRestoreDialog(saved) {
            return new Promise((resolve) => {
                // 在数据监控页面不显示恢复对话框
                if (window.location.pathname === '/monitor') {
                    resolve(false);
                    return;
                }

                const existing = document.querySelector('.reading-restore-dialog');
                if (existing) existing.remove();

                const dialog = document.createElement('div');
                dialog.className = 'reading-restore-dialog';
                dialog.innerHTML = `
                    <div class="reading-restore-content">
                        <div class="reading-restore-icon">📖</div>
                        <div class="reading-restore-title">继续阅读</div>
                        <div class="reading-restore-info">
                            上次阅读到 ${saved.position.percent}%<br>
                            ${saved.position.headingText || ''}
                        </div>
                        <div class="reading-restore-actions">
                            <button class="btn-restore">回到上次位置</button>
                            <button class="btn-restart">从头开始</button>
                        </div>
                    </div>
                `;

                document.body.appendChild(dialog);

                const btnRestore = dialog.querySelector('.btn-restore');
                const btnRestart = dialog.querySelector('.btn-restart');

                btnRestore.addEventListener('click', () => {
                    dialog.remove();
                    resolve(true);
                });

                btnRestart.addEventListener('click', () => {
                    dialog.remove();
                    resolve(false);
                });

                setTimeout(() => {
                    if (document.body.contains(dialog)) {
                        dialog.remove();
                        resolve(false);
                    }
                }, 10000);
            });
        }

        showWelcomeTip() {
            console.log('[Reading] First time reading this document');
        }

        throttle(fn, wait) {
            let lastTime = 0;
            return () => {
                const now = Date.now();
                if (now - lastTime >= wait) {
                    lastTime = now;
                    fn.call(this);
                }
            };
        }

        scheduleSave() {
            if ('requestIdleCallback' in window) {
                requestIdleCallback(() => this.savePosition(), { timeout: 2000 });
            } else {
                setTimeout(() => this.savePosition(), 1000);
            }
        }

        detectDeviceType() {
            const ua = navigator.userAgent;
            if (/iPad|Android.*Tablet/i.test(ua)) return 'tablet';
            if (/Mobile|Android|iPhone/i.test(ua)) return 'mobile';
            return 'desktop';
        }
    }

    // ==================== 进度条组件 ====================
    class ReadingProgressBar {
        constructor() {
            this.element = null;
            this.fillElement = null;
            this.textElement = null;
        }

        create() {
            if (document.getElementById('readingProgressBar')) return;

            const bar = document.createElement('div');
            bar.id = 'readingProgressBar';
            bar.className = 'reading-progress-bar';
            bar.innerHTML = `
                <div class="reading-progress-fill" id="readingProgressFill"></div>
                <span class="reading-progress-text" id="readingProgressText">0%</span>
            `;

            document.body.appendChild(bar);

            this.element = bar;
            this.fillElement = document.getElementById('readingProgressFill');
            this.textElement = document.getElementById('readingProgressText');

            this.addStyles();
        }

        addStyles() {
            if (document.getElementById('readingProgressStyles')) return;

            const styles = document.createElement('style');
            styles.id = 'readingProgressStyles';
            styles.textContent = `
                .reading-progress-bar {
                    position: fixed;
                    top: 0;
                    left: 0;
                    right: 0;
                    height: 3px;
                    background: rgba(0, 0, 0, 0.1);
                    z-index: 9999;
                }
                .reading-progress-fill {
                    height: 100%;
                    background: linear-gradient(90deg, #4CAF50, #8BC34A);
                    width: 0%;
                    transition: width 0.1s ease;
                }
                .reading-progress-text {
                    position: absolute;
                    right: 10px;
                    top: 5px;
                    font-size: 12px;
                    color: #666;
                }
                .reading-restore-dialog {
                    position: fixed;
                    top: 80px;
                    right: 20px;
                    background: white;
                    border-radius: 8px;
                    box-shadow: 0 4px 20px rgba(0,0,0,0.15);
                    padding: 20px;
                    z-index: 10000;
                    max-width: 300px;
                    animation: slideIn 0.3s ease;
                }
                @keyframes slideIn {
                    from { transform: translateX(100%); opacity: 0; }
                    to { transform: translateX(0); opacity: 1; }
                }
                .reading-restore-icon {
                    font-size: 32px;
                    text-align: center;
                    margin-bottom: 10px;
                }
                .reading-restore-title {
                    font-size: 16px;
                    font-weight: bold;
                    text-align: center;
                    margin-bottom: 10px;
                }
                .reading-restore-info {
                    font-size: 14px;
                    color: #666;
                    text-align: center;
                    margin-bottom: 15px;
                }
                .reading-restore-actions {
                    display: flex;
                    gap: 10px;
                    justify-content: center;
                }
                .reading-restore-actions button {
                    padding: 8px 16px;
                    border: none;
                    border-radius: 4px;
                    cursor: pointer;
                    font-size: 14px;
                }
                .btn-restore {
                    background: #4CAF50;
                    color: white;
                }
                .btn-restore:hover {
                    background: #45a049;
                }
                .btn-restart {
                    background: #f0f0f0;
                    color: #666;
                }
                .btn-restart:hover {
                    background: #e0e0e0;
                }
            `;
            document.head.appendChild(styles);
        }

        update(percent) {
            if (this.fillElement) {
                this.fillElement.style.width = percent + '%';
            }
            if (this.textElement) {
                this.textElement.textContent = Math.round(percent) + '%';
            }
        }
    }

    // ==================== 导出 ====================
    global.ReadingManager = ReadingManager;
    global.ReadingProgressBar = ReadingProgressBar;

    // 自动初始化
    document.addEventListener('DOMContentLoaded', () => {
        const progressBar = new ReadingProgressBar();
        progressBar.create();

        // 监听滚动更新进度条
        window.addEventListener('scroll', () => {
            const scrollTop = window.pageYOffset || document.documentElement.scrollTop;
            const docHeight = document.documentElement.scrollHeight - document.documentElement.clientHeight;
            const percent = docHeight > 0 ? (scrollTop / docHeight * 100) : 0;
            progressBar.update(percent);
        });
    });

})(window);
