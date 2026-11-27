async function 同核匣内结果(回收号, 池键, 前缀) {
  const [rows, pools, 规] = await Promise.all([
    租约台.getJSON('/api/回收'),
    租约台.getJSON('/api/资源池'),
    租约台.getJSON('/api/租账规').catch(() => ({})),
  ]);
  const box = rows.find((x) => x.回收号 === 回收号);
  const pool = pools.find((x) => x.池键 === 池键);
  const 状态 = box ? box.状态 : '列表缺失';
  const 占用 = pool ? `${pool.已占}/${pool.容量}` : '占用详情缺失';
  const 策略 = 规['回收策略'] || '到期进匣待处置';
  return `${前缀}；作废列表=${状态}；占用详情=${占用}（作废不得加回占用）；匣设置=${策略}；列表/占用/设置三源同核`;
}

async function 刷新回收() {
  const rows = await 租约台.getJSON('/api/回收');
  const tb = document.getElementById('回收表');
  tb.innerHTML = '';
  for (const r of rows) {
    const tr = document.createElement('tr');
    let ops = '';
    if (r.状态 === '待回收') {
      ops =
        '<button class="按钮 琥珀" data-act="ok" data-id="' + 租约台.安全文本(r.回收号) + '">确认回收</button>' +
        '<button class="按钮 次" data-act="void" data-key="' + 租约台.安全文本(r.池键) + '" data-id="' + 租约台.安全文本(r.回收号) + '">作废</button>';
    }
    tr.innerHTML =
      '<td>' + 租约台.安全文本(r.回收号) + '</td>' +
      '<td>' + 租约台.安全文本(r.租约号) + '</td>' +
      '<td>' + 租约台.安全文本(r.原因) + '</td>' +
      '<td>' + 租约台.状态徽章(r.状态) + '</td>' +
      '<td>' + 租约台.安全文本(租约台.格式化时刻(r.入匣时)) + '</td>' +
      '<td class="工具条">' + ops + '</td>';
    tb.appendChild(tr);
  }
  tb.querySelectorAll('button').forEach((b) => {
    b.onclick = async () => {
      const msg = document.getElementById('操作结果');
      const id = b.dataset.id;
      let out = null;
      try {
        if (b.dataset.act === 'ok') {
          out = await 租约台.postJSON('/api/回收/确认', { 回收号: id });
          msg.textContent = `${out.消息 || '确认回收已记'}：${id}`;
        } else {
          out = await 租约台.postJSON('/api/回收/作废', { 回收号: id, 原因: '页面作废' });
          const key = (out && out.池键) || b.dataset.key || '';
          msg.textContent = await 同核匣内结果(id, key, out.消息 || '作废已记');
        }
        msg.dataset.kind = 'ok';
      } catch (e) {
        msg.dataset.kind = 'error';
        msg.textContent = e.冲突
          ? `${e.message}；冲突操作已拒回刷`
          : (e.message || '操作失败') + '；正在回刷列表';
      } finally {
        // 冲突也必须以服务端最终状态回刷，不能让两个操作员的旧页面互相覆盖。
        await 刷新回收();
      }
    };
  });
}

document.getElementById('扫描钮').onclick = async () => {
  const out = await 租约台.postJSON('/api/回收/扫描逾期', {});
  document.getElementById('扫描结果').textContent =
    '处理 ' + (out.处理 ? out.处理.length : 0) + ' 条逾期租约';
  await 刷新回收();
};
document.getElementById('刷新钮').onclick = () => 刷新回收();

刷新回收();
