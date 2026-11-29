// ==UserScript==
// @name         MOOC Agent 练习题目只读采集助手 (本地+自动解图)
// @namespace    http://127.0.0.1:8765/
// @version      0.3.0
// @description  在用户有权访问的学习通练习页一键采集题目、自动将电路图/波形图/公式图片内联并触发本地 AGY 多模态求解（支持嵌套跨子域 iframe；仅只读提取，不自动提交、不发送 Cookie、不绕过任何限制）
// @author       MOOC Agent
// @match        *://*.chaoxing.com/*
// @match        *://*.fanya.chaoxing.com/*
// @match        *://127.0.0.1/*
// @match        *://localhost/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @connect      localhost
// @connect      *
// @license      MIT
// ==/UserScript==

(function () {
  'use strict';

  const LOCAL_API = 'http://127.0.0.1:8765/api/ingest/html';
  const QUESTION_SELECTOR = [
    '.questionLi',
    'div[id^="question"]',
    '.TiMu',
    '.newTiMu',
    '.singleQuesId',
    '.mark_item',
    '.Py-mian1',
    '.padBom50',
    '[data-question-id]',
  ].join(', ');
  const FALLBACK_STEM_SELECTOR = '.Zy_TItle, .mark_name, .stem_answer, .answerBg';
  const MSG_REQ = 'MOOC_AGENT_COLLECT_REQ_V3';
  const MSG_RES = 'MOOC_AGENT_COLLECT_RES_V3';

  function deduplicateNested(nodes) {
    const nodeSet = new Set(nodes);
    return nodes.filter((node) => {
      let p = node.parentElement;
      while (p) {
        if (nodeSet.has(p)) return false;
        p = p.parentElement;
      }
      return true;
    });
  }

  function findQuestionElements(doc) {
    let nodes = Array.from(doc.querySelectorAll(QUESTION_SELECTOR)).filter(
      (el) => (el.innerText || '').trim().length > 2 || el.querySelector('img')
    );
    if (nodes.length > 0) {
      return deduplicateNested(nodes);
    }

    // Heuristic fallback: locate stem/option elements and walk up to enclosing question card
    const stems = Array.from(doc.querySelectorAll(FALLBACK_STEM_SELECTOR));
    const cards = [];
    for (const s of stems) {
      const card =
        s.closest('div[id^="question"], .questionLi, .TiMu, li, section, article') ||
        s.parentElement;
      if (card && card !== doc.body && card !== doc.documentElement) {
        cards.push(card);
      }
    }
    return deduplicateNested(cards);
  }

  function imageToDataUrlViaCanvas(imgEl) {
    try {
      if (!imgEl.complete || !imgEl.naturalWidth) return null;
      const canvas = document.createElement('canvas');
      canvas.width = imgEl.naturalWidth;
      canvas.height = imgEl.naturalHeight;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(imgEl, 0, 0);
      return canvas.toDataURL('image/png');
    } catch (_tainted) {
      return null;
    }
  }

  function fetchImageAsDataUrl(url) {
    return new Promise((resolve) => {
      if (!url || url.startsWith('data:')) {
        resolve(url || null);
        return;
      }
      GM_xmlhttpRequest({
        method: 'GET',
        url,
        responseType: 'blob',
        timeout: 8000,
        onload: (resp) => {
          if (resp.status !== 200 || !resp.response) {
            resolve(null);
            return;
          }
          try {
            const reader = new FileReader();
            reader.onloadend = () => resolve(typeof reader.result === 'string' ? reader.result : null);
            reader.onerror = () => resolve(null);
            reader.readAsDataURL(resp.response);
          } catch (_e) {
            resolve(null);
          }
        },
        onerror: () => resolve(null),
        ontimeout: () => resolve(null),
      });
    });
  }

  async function cloneAndInlineImages(elements) {
    const clones = [];
    for (const el of elements) {
      const origImgs = Array.from(el.querySelectorAll('img'));
      const clone = el.cloneNode(true);
      const cloneImgs = Array.from(clone.querySelectorAll('img'));
      for (let i = 0; i < cloneImgs.length; i++) {
        const orig = origImgs[i];
        const target = cloneImgs[i];
        const rawSrc = orig?.currentSrc || orig?.src || target.getAttribute('src') || '';
        if (!rawSrc || rawSrc.startsWith('data:')) continue;
        let dataUrl = orig ? imageToDataUrlViaCanvas(orig) : null;
        if (!dataUrl && /^https?:\/\//i.test(rawSrc)) {
          dataUrl = await fetchImageAsDataUrl(rawSrc);
        }
        if (dataUrl) {
          target.setAttribute('src', dataUrl);
        }
      }
      clones.push(clone);
    }
    return clones;
  }

  function sendToLocal(clones, cb) {
    const wrapper = document.createElement('div');
    clones.forEach((n) => wrapper.appendChild(n));
    const payload = {
      html: `<html><head><title>${document.title || ''}</title></head><body>${wrapper.innerHTML}</body></html>`,
      source: {
        platform: 'chaoxing',
        page_title: document.title || '',
        page_url: window.location.origin + window.location.pathname,
        course_name: (document.querySelector('.courseName, .mark_title, h1')?.textContent || '').trim(),
      },
      auto_solve: true,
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
  window.addEventListener('message', async (event) => {
    const data = event.data;
    if (!data || typeof data !== 'object' || data.type !== MSG_REQ) return;

    broadcastToChildFrames(data);

    const direct = findQuestionElements(document);
    if (direct.length > 0) {
      const clones = await cloneAndInlineImages(direct);
      sendToLocal(clones, (result) => {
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
  });

  if (window.top !== window.self) {
    return;
  }

  function createFloatingButton() {
    if (document.getElementById('mooc-agent-collect-btn')) return;
    const btn = document.createElement('button');
    btn.id = 'mooc-agent-collect-btn';
    btn.textContent = '采集本页+自动解图 → 本地题库';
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

    btn.addEventListener('click', async () => {
      const reqId = 'req_' + Date.now();
      let total = 0;
      let inserted = 0;
      let deduped = 0;
      let autoSolved = false;
      let responded = 0;
      let firstError = null;

      btn.disabled = true;
      btn.textContent = '正在扫描题目并自动抓图...';

      const onFrameRes = (event) => {
        const msg = event.data;
        if (!msg || msg.type !== MSG_RES || msg.reqId !== reqId) return;
        responded += 1;
        if (msg.result && msg.result.ok) {
          total += msg.result.data.total || 0;
          inserted += msg.result.data.inserted || 0;
          deduped += msg.result.data.deduped || 0;
          if (msg.result.data.auto_solve_triggered) autoSolved = true;
        } else if (msg.result && !firstError) {
          firstError = msg.result.error;
        }
      };
      window.addEventListener('message', onFrameRes);

      const topDirect = findQuestionElements(document);
      if (topDirect.length > 0) {
        const clones = await cloneAndInlineImages(topDirect);
        sendToLocal(clones, (result) => {
          window.postMessage({ type: MSG_RES, reqId, frameUrl: 'top', result }, '*');
        });
      }

      broadcastToChildFrames({ type: MSG_REQ, reqId });

      setTimeout(() => {
        window.removeEventListener('message', onFrameRes);
        btn.disabled = false;
        btn.textContent = '采集本页+自动解图 → 本地题库';

        if (firstError) {
          alert(firstError);
          return;
        }
        if (responded > 0 && total > 0) {
          const solveTip = autoSolved
            ? '后台已自动启动 AGY 多模态并行求解（电路图/公式图自动用高精度模型），几秒后木金查题即可直接命中缓存！'
            : '题目已在本地题库中，木金查题可直接命中缓存！';
          alert(`采集完成！共提取 ${total} 题（新增 ${inserted}，去重 ${deduped}）。\n${solveTip}`);
          return;
        }
        alert(
          '未在当前页面检测到题目容器。\n' +
            '提示：\n' +
            '1. 当前页面主机名：' +
            window.location.host +
            '（若是学校独立域名而非 chaoxing.com，请在脚本 @match 中加上该域名）\n' +
            '2. 若题目在木金查题中已能正常触发，本地后端也会自动提取题干中的图片 URL 并调 AGY 多模态求解。'
        );
      }, 3200);
    });

    document.body.appendChild(btn);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', createFloatingButton);
  } else {
    createFloatingButton();
  }
})();
