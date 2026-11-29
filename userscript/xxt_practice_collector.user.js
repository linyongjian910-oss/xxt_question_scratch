// ==UserScript==
// @name         MOOC Agent 练习题目只读采集助手 (本地)
// @namespace    http://127.0.0.1:8765/
// @version      0.2.0
// @description  在用户有权访问的学习通练习页手动点击采集题目并发送到本地 MOOC Agent（支持跨子域嵌套 iframe；仅只读提取，不自动提交、不发送 Cookie、不绕过任何限制）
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
  const QUESTION_SELECTOR =
    '.questionLi, .TiMu, .newTiMu, .singleQuesId, .mark_item, .Py-mian1, [data-question-id]';
  const MSG_REQ = 'MOOC_AGENT_COLLECT_REQ_V2';
  const MSG_RES = 'MOOC_AGENT_COLLECT_RES_V2';

  function collectDirectQuestions(doc) {
    const nodes = Array.from(doc.querySelectorAll(QUESTION_SELECTOR));
    const nodeSet = new Set(nodes);
    const out = [];
    for (const node of nodes) {
      let p = node.parentElement;
      let nested = false;
      while (p) {
        if (nodeSet.has(p)) {
          nested = true;
          break;
        }
        p = p.parentElement;
      }
      if (!nested) {
        out.push(node.cloneNode(true));
      }
    }
    return out;
  }

  function sendToLocal(nodes, cb) {
    const wrapper = document.createElement('div');
    nodes.forEach((n) => wrapper.appendChild(n));
    const payload = {
      html: `<html><head><title>${document.title || ''}</title></head><body>${wrapper.innerHTML}</body></html>`,
      source: {
        platform: 'chaoxing',
        page_title: document.title || '',
        page_url: window.location.origin + window.location.pathname,
        course_name: (document.querySelector('.courseName, .mark_title, h1')?.textContent || '').trim(),
      },
    };
    GM_xmlhttpRequest({
      method: 'POST',
      url: LOCAL_API,
      headers: { 'Content-Type': 'application/json' },
      data: JSON.stringify(payload),
      onload: (resp) => {
        try {
          const data = JSON.parse(resp.responseText);
          cb({ ok: true, data });
        } catch (e) {
          cb({ ok: false, error: '本地服务响应异常: HTTP ' + resp.status });
        }
      },
      onerror: () => {
        cb({
          ok: false,
          error: '无法连接到 http://127.0.0.1:8765，请确认终端已运行 ./start.sh 且 ScriptCat 已放行 127.0.0.1。',
        });
      },
    });
  }

  function broadcastToChildFrames(msg) {
    const frames = document.querySelectorAll('iframe');
    frames.forEach((f) => {
      try {
        if (f.contentWindow) {
          f.contentWindow.postMessage(msg, '*');
        }
      } catch (_e) {
        // Ignore inaccessible frames
      }
    });
  }

  // Every frame (including nested cross-subdomain Chaoxing quiz iframes) listens for collect broadcasts
  window.addEventListener('message', (event) => {
    const data = event.data;
    if (!data || typeof data !== 'object') return;

    if (data.type === MSG_REQ) {
      // Forward downward to deeper nested iframes (Chaoxing often nests 2-3 levels!)
      broadcastToChildFrames(data);

      const direct = collectDirectQuestions(document);
      if (direct.length > 0) {
        sendToLocal(direct, (result) => {
          try {
            window.top.postMessage(
              { type: MSG_RES, reqId: data.reqId, frameUrl: window.location.pathname, result },
              '*'
            );
          } catch (_e) {
            // Ignore
          }
        });
      }
    }
  });

  // Render a single floating button on the top-level window
  if (window.top !== window.self) {
    return;
  }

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
      const reqId = 'req_' + Date.now();
      let total = 0;
      let inserted = 0;
      let deduped = 0;
      let responded = 0;
      let firstError = null;

      btn.disabled = true;
      btn.textContent = '正在扫描页面及嵌套 iframe...';

      const onFrameRes = (event) => {
        const msg = event.data;
        if (!msg || msg.type !== MSG_RES || msg.reqId !== reqId) return;
        responded += 1;
        if (msg.result && msg.result.ok) {
          total += msg.result.data.total || 0;
          inserted += msg.result.data.inserted || 0;
          deduped += msg.result.data.deduped || 0;
        } else if (msg.result && !firstError) {
          firstError = msg.result.error;
        }
      };
      window.addEventListener('message', onFrameRes);

      // 1. Check top frame directly
      const topDirect = collectDirectQuestions(document);
      if (topDirect.length > 0) {
        sendToLocal(topDirect, (result) => {
          window.postMessage({ type: MSG_RES, reqId, frameUrl: 'top', result }, '*');
        });
      }

      // 2. Broadcast to all nested child iframes (works across mooc2-ans <-> mooc1 cross-subdomain!)
      broadcastToChildFrames({ type: MSG_REQ, reqId });

      // Wait briefly for all frames + localhost HTTP responses
      setTimeout(() => {
        window.removeEventListener('message', onFrameRes);
        btn.disabled = false;
        btn.textContent = '采集本页练习题 → 本地题库';

        if (firstError) {
          alert(firstError);
          return;
        }
        if (responded > 0 && total > 0) {
          alert(
            `采集完成！共提取 ${total} 题（新增 ${inserted}，去重 ${deduped}）。请访问 http://127.0.0.1:8765 点击「批量求解未答题」。`
          );
          return;
        }
        alert(
          '未在当前页面及嵌套 iframe 中检测到标准练习题容器。\n' +
            '说明：\n' +
            '1. 请确认已点开到「具体显示题目和选项」的测验/作业页面（不是目录页或视频页）。\n' +
            '2. 也可以直接用木金网课助手查题，本地服务现已支持未命中时自动现场调用 AGY 求解。'
        );
      }, 2200);
    });

    document.body.appendChild(btn);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', createFloatingButton);
  } else {
    createFloatingButton();
  }
})();
