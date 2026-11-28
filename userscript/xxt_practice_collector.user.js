// ==UserScript==
// @name         MOOC Agent 练习题目只读采集助手 (本地)
// @namespace    http://127.0.0.1:8765/
// @version      0.1.0
// @description  在用户有权访问的学习通练习页手动点击采集题目并发送到本地 MOOC Agent（仅只读提取，不自动提交、不发送 Cookie、不绕过任何限制）
// @author       MOOC Agent
// @match        *://*.chaoxing.com/*
// @match        *://127.0.0.1/*
// @match        *://localhost/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @connect      localhost
// @license      MIT
// ==/UserScript==

(function () {
  'use strict';

  const LOCAL_API = 'http://127.0.0.1:8765/api/ingest/html';

  function createFloatingButton() {
    if (document.getElementById('mooc-agent-collect-btn')) return;
    const btn = document.createElement('button');
    btn.id = 'mooc-agent-collect-btn';
    btn.textContent = '采集本页练习题 → 本地题库';
    Object.assign(btn.style, {
      position: 'fixed',
      right: '18px',
      bottom: '22px',
      zIndex: '999999',
      padding: '10px 14px',
      borderRadius: '8px',
      border: 'none',
      background: '#0284c7',
      color: '#ffffff',
      fontSize: '13px',
      fontWeight: '600',
      cursor: 'pointer',
      boxShadow: '0 4px 12px rgba(0,0,0,0.25)',
    });

    btn.addEventListener('click', () => {
      // Only send sanitized question container HTML — never cookies, tokens, or auth headers
      const containers = document.querySelectorAll('.questionLi, .TiMu, .singleQuesId, [data-question-id]');
      if (!containers.length) {
        alert('未在当前页面检测到标准练习题容器（如 .questionLi / .TiMu）。若题目在 iframe 内，请在对应帧内使用或先另存网页。');
        return;
      }
      const wrapper = document.createElement('div');
      containers.forEach((node) => {
        wrapper.appendChild(node.cloneNode(true));
      });
      const payload = {
        html: `<html><head><title>${document.title}</title></head><body>${wrapper.innerHTML}</body></html>`,
        source: {
          platform: 'chaoxing',
          page_title: document.title || '',
          page_url: window.location.origin + window.location.pathname,
          course_name: (document.querySelector('.courseName, .mark_title, h1')?.textContent || '').trim(),
        },
      };

      btn.disabled = true;
      btn.textContent = '正在发送到本地...';

      GM_xmlhttpRequest({
        method: 'POST',
        url: LOCAL_API,
        headers: { 'Content-Type': 'application/json' },
        data: JSON.stringify(payload),
        onload: (resp) => {
          btn.disabled = false;
          btn.textContent = '采集本页练习题 → 本地题库';
          try {
            const data = JSON.parse(resp.responseText);
            alert(`采集完成！共提取 ${data.total} 题（新增 ${data.inserted}，去重 ${data.deduped}）。请访问 http://127.0.0.1:8765 查看或批量求解。`);
          } catch (e) {
            alert('本地服务响应异常: ' + resp.status);
          }
        },
        onerror: () => {
          btn.disabled = false;
          btn.textContent = '采集本页练习题 → 本地题库';
          alert('无法连接到 http://127.0.0.1:8765，请先运行 ./start.sh 启动本地服务，并在 ScriptCat 中允许访问 127.0.0.1。');
        },
      });
    });

    document.body.appendChild(btn);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', createFloatingButton);
  } else {
    createFloatingButton();
  }
})();
