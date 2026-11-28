async function 填池下拉(sel) {
  const rows = await 租约台.getJSON('/api/资源池');
  sel.innerHTML = '';
  for (const r of rows) {
    if (!r.启用) continue;
    const o = document.createElement('option');
    o.value = r.池键;
    o.textContent = r.名称 + ' (' + r.池键 + ')';
    sel.appendChild(o);
  }
}

function 优先徽章(级) {
  const n = Number(级) || 0;
  const cls = n >= 8 ? '高' : n >= 4 ? '中' : '低';
  return '<span class="徽章 优先' + cls + '">P' + 租约台.安全文本(n) + '</span>';
}

async function 刷新租约() {
  const st = document.getElementById('状态筛').value;
  const url = st ? '/api/租约?状态=' + encodeURIComponent(st) : '/api/租约';
  const rows = await 租约台.getJSON(url);
  const tb = document.getElementById('租约表');
  tb.innerHTML = '';
  for (const r of rows) {
    const tr = document.createElement('tr');
    const 可排 = ['生效中', '已续约'].includes(r.状态);
    const act =
      (r.状态 === '待生效'
        ? '<button class="按钮" data-act="激活" data-id="' + 租约台.安全文本(r.租约号) + '">激活</button>'
        : '') +
      (可排
        ? '<button class="按钮" data-act="入队" data-id="' + 租约台.安全文本(r.租约号) + '">入续约队</button>' +
          '<button class="按钮 次" data-act="优先" data-id="' + 租约台.安全文本(r.租约号) + '">设优先级</button>'
        : '');
    tr.innerHTML =
      '<td>' + 租约台.安全文本(r.租约号) + '</td>' +
      '<td>' + 优先徽章(r.优先级) + '</td>' +
      '<td>' + 租约台.安全文本(r.租户) + '</td>' +
      '<td>' + 租约台.安全文本(r.池键) + '</td>' +
      '<td>' + 租约台.状态徽章(r.状态) + '</td>' +
      '<td>' + 租约台.安全文本(租约台.格式化时刻(r.到期时刻)) + '</td>' +
      '<td class="工具条">' + act + '</td>';
    tb.appendChild(tr);
  }
  tb.querySelectorAll('button').forEach((b) => {
    b.onclick = async () => {
      const id = b.dataset.id;
      try {
        if (b.dataset.act === '激活') {
          await 租约台.postJSON('/api/租约/激活', { 租约号: id });
        } else if (b.dataset.act === '入队') {
          await 租约台.postJSON('/api/续约/入队', { 租约号: id });
        } else {
          const 当前 = rows.find((x) => x.租约号 === id);
          const n = prompt('优先级 0～100（越大越靠前）', String(当前 ? 当前.优先级 : 0));
          if (n !== null) await 租约台.postJSON('/api/租约/优先级', { 租约号: id, 优先级: Number(n) });
        }
        await 刷新租约();
        await 刷新队列();
      } catch (e) {
        alert(e.message);
      }
    };
  });
}

async function 刷新队列() {
  const 数 = await 租约台.getJSON('/api/续约/队列');
  const tb = document.getElementById('队列表');
  tb.innerHTML = '';
  for (const r of 数.队列) {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td>' + 租约台.安全文本(r.入队序) + '</td>' +
      '<td>' + 租约台.安全文本(r.租约号) + '</td>' +
      '<td>' + 优先徽章(r.优先级) + '</td>' +
      '<td>' + 租约台.状态徽章(r.状态) + '</td>' +
      '<td>' + 租约台.安全文本(r.租户) + '</td>';
    tb.appendChild(tr);
  }
  document.getElementById('队列读轨').textContent =
    '读轨 ' + 数.读轨 + ' · 待续约 ' + 数.调度.length + ' 条 · 归档 ' + 数.归档.length + ' 条';
}

document.getElementById('申领钮').onclick = async () => {
  const msg = document.getElementById('申领消息');
  try {
    const row = await 租约台.postJSON('/api/租约/申领', {
      池键: document.getElementById('申领池').value,
      租户: document.getElementById('申领租户').value,
      租期分钟: Number(document.getElementById('申领分钟').value),
      优先级: Number(document.getElementById('申领优先级').value),
      立即生效: document.getElementById('申领立即').value === '1',
    });
    msg.textContent = '已申领 ' + row.租约号 + ' 状态 ' + row.状态 + ' 优先级 ' + row.优先级;
    await 刷新租约();
    await 刷新队列();
  } catch (e) {
    msg.textContent = e.message;
  }
};

document.getElementById('刷新钮').onclick = () => 刷新租约();
document.getElementById('状态筛').onchange = () => 刷新租约();
document.getElementById('队列刷新').onclick = () => 刷新队列();

填池下拉(document.getElementById('申领池'));
刷新租约();
刷新队列();
