'use strict';
// Minimal service worker: it only makes the admin installable as an app.
// It caches nothing, so the admin always shows live data.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});  // pass everything straight to the network