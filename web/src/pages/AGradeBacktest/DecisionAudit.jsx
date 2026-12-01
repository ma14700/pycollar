import React from 'react';
import { Alert, Tag } from 'antd';

const number = value => Number.isFinite(value) ? value.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) : '—';
const grade = { A: '🏆 A 级', B: '⚠️ B 级', C: '🚫 C 级' };

export function ScenarioPaths({ decision }) {
    if (![decision?.ma20, decision?.ma55].every(Number.isFinite)) return null;
    const upper = number(Math.max(decision.ma20, decision.ma55));
    const lower = number(Math.min(decision.ma20, decision.ma55));
    return <details className="ag-trade-checks">
        <summary>未来 5–6 根 60m · N 字情景</summary>
        <ul className="ag-scenario-list">
            <li><span>向上</span><small>第 1–2 根收上 {upper}，第 3–4 根回踩守住并收回，第 5–6 根再收过反弹高点。回踩收破 {lower} 则失效。</small></li>
            <li><span>向下</span><small>第 1–2 根收破 {lower}，第 3–4 根反抽受阻并收回其下，第 5–6 根再收破回落低点。反抽收上 {upper} 则失效。</small></li>
        </ul>
    </details>;
}

export function RedLines({ decision, labels, counts }) {
    if (!decision?.red_lines) return null;
    return <details className="ag-trade-checks">
        <summary>五条红线 · 已收盘定型</summary>
        <ul className="ag-audit-list">{Object.entries(labels || {}).map(([key, label]) => {
            const state = decision.red_lines[key];
            return <li key={key}><span>{label}</span><span><Tag color={state ? 'error' : state == null ? 'warning' : 'default'}>
                {state ? '触发' : state == null ? '未核实' : '未触发'}</Tag>{counts && <small>区间 {counts[key] || 0} 根</small>}</span></li>;
        })}</ul>
    </details>;
}

export default function DecisionAudit({ result, openTrade }) {
    const decision = result.latest;
    if (!decision) return null;
    const gradeCode = openTrade?.grade || decision.grade;
    const currentScore = openTrade?.score ?? decision.score;
    const paused = decision.grade === 'C' && !decision.holding;
    const direction = decision.queued_exit ? '平仓信号已确认，下一根开盘撮合' : decision.holding ? '继续持有' : paused
        ? '空仓观望' : `做${decision.direction === 1 ? '多' : '空'}（待下一根开盘复核）`;
    const sign = decision.direction;
    const intraday = result.data_info.partial_hour;
    const alerts = [
        decision.reason && !decision.holding ? decision.reason : null,
        decision.low_volume ? '日成交不足 5 万手或成交量缺失，按轻仓上限处理。' : null,
        !decision.calendar_covered ? '宏观日历缺少未来 48 小时覆盖，环境项 0 分，限制新开仓。' : null,
    ].filter(Boolean);
    return <section className="ag-result-pane ag-decision" aria-label="最后一根已收盘信号">
        <h3>【综合评级：{grade[gradeCode]}（{currentScore} / 6 分）｜操作指令：{direction}】</h3>
        <p><Tag color="blue">已收盘定型</Tag> {decision.time}
            {intraday && <><Tag color="gold">盘中进行中</Tag> 预计 {intraday} 收盘，仅预警</>}</p>
        <dl className="ag-trade-levels">
            <div><dt>距本时段闭市</dt><dd>{number(decision.close_minutes)} 分钟</dd></div>
            <div><dt>下一项已知 ★4</dt><dd>{decision.macro_title || (decision.calendar_covered ? '覆盖区间内暂无' : '未核实')}
                {decision.macro_title && ` · ${number(decision.macro_minutes)} 分钟后`}</dd></div>
            <div><dt>合约相对加权价差</dt><dd>{number(decision.basis)} 点</dd></div>
            <div><dt>加权持仓变化 / MA144</dt><dd>{number(decision.w_oi_pct)}% / {number(decision.weighted_ma144)}</dd></div>
        </dl>
        {alerts.length > 0 && <Alert showIcon type="warning" message={alerts.join(' ')} />}
        {decision.missing.length > 0 && <p>数据缺口  {decision.missing.join('、')}</p>}
        <p>突发基本面与移仓风险需要对应时点的历史数据。合约相对加权价差按同一时点计算。</p>
        <details className="ag-trade-checks">
            <summary>六项评分 · 当前已收盘 K 线</summary>
            <ul className="ag-audit-list">{Object.entries(result.check_labels).map(([key, label]) => <li key={key}><span>{label}</span><small>{decision.checks[key] ? '1 分' : '0 分'}</small></li>)}</ul>
        </details>
        <RedLines decision={decision} labels={result.red_line_labels} counts={result.audit_counts} />
        {result.audit_counts?.size_blocked > 0 && <p>区间内有 {result.audit_counts.size_blocked} 次符合评级但保证金或风险额度不足一手。</p>}
        {!paused && !decision.holding && <p>计划 {decision.lots} 手（{number(100 * decision.weight)}%），参考价 {number(decision.price)}，硬止损 {number(decision.stop)}，
            +1R 保本触发 {number(decision.price + sign * decision.risk)}，减半触发 {number(decision.price + sign * decision.risk * (gradeCode === 'A' ? 3 : 2))}。
            连续两根 60m 收盘反向穿过 MA20，下一根开盘退出。</p>}
        <ScenarioPaths decision={decision} />
    </section>;
}
