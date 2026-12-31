import React from 'react';
import { Alert, Col, Form, Input, Radio, Row, Select, Switch, InputNumber } from 'antd';
import RiskRewardInputs from '../../components/RiskRewardInputs';
import PointExitInputs from '../../components/PointExitInputs';
import { STAGE_C, STAGE_PLUS, STAGE_C1, STAGE_C2, STAGE_CATR1, STAGE_CATR2, STAGE_CATR_BALANCED, isStageC, isStageCATR, usesStageReentry, DUAL90, STAGE_GUARD, strategyOptions, defaultStrategyParameters, isFixedMA144Strategy, isMA55144Strategy, isFusionStrategy, requiresEvenLots, fixedLotError, OPTIMIZABLE_STRATEGIES, FIXED_CROSS_STRATEGY } from '../../utils/backtestStrategies';
import { getMA144ExitStrategy } from '../../utils/ma144ExitStrategies';
import { DEFAULT_FIXED_LOTS } from '../../utils/tradingDefaults';

const { Option } = Select;
const defaultReentryStop = defaultStrategyParameters(FIXED_CROSS_STRATEGY).reentry_stop_loss_points;

const FUSION_STRATEGY_TIPS = {
  FusionS1BEStrategy: {
    title: 'S1-BE · 融合守盈（先保本再减半 · 推荐）',
    desc: '期货 60 分钟策略，自动用 15 分钟行情合成并判断盘中止损与保本。MA20/55 交叉入场，死水盘跳过。止损后同向回踩可补票 1 次，推保本后连续 2 根收盘破 MA20 才平半仓。',
  },
  FusionS1Strategy: {
    title: 'S1 · 融合守盈（破 MA20 直接减半）',
    desc: '60m 交叉点火+死水跳过+回踩补票 1 次+1R 保本；任意时候连续 2 根收盘破 MA20 先平半仓锁盈，剩半仓拿到 MA20/55 反叉。（建议固定手数 ≥2）',
  },
  FusionS1WinStrategy: {
    title: 'S1-Win · 融合守盈（浮盈时破 MA20 再减半）',
    desc: '60m 交叉点火+死水跳过+回踩补票 1 次+1R 保本；仅当持仓处于浮盈状态时，连续 2 根破 MA20 才平半仓，剩半仓拿到 MA20/55 反叉。（建议固定手数 ≥2）',
  },
  FusionS2Strategy: {
    title: 'S2 · 融合奔跑（不减半全仓拿反叉）',
    desc: '60m 交叉点火+死水跳过+回踩补票 1 次+1R 保本；中途破 MA20 不减半，全仓一直拿到 MA20/55 反向交叉才平仓反手。',
  },
};

const DUAL_MA_STRATEGIES = new Set([
  'FusionS1BEStrategy',
  'FusionS1Strategy',
  'FusionS1WinStrategy',
  'FusionS2Strategy',
  'TrendFollowingStrategy',
  'MA20MA55CrossoverStrategy',
  'MA20MA55PartialTakeProfitStrategy',
  'StockMA20MA55LongOnlyStrategy',
  'DualMAFixedTPSLStrategy',
  'MA20MA55RiskRewardStrategy',
  'MA20MA55RR3Strategy',
  FIXED_CROSS_STRATEGY,
  'MA20MA55PointExitStrategy',
  STAGE_C, STAGE_PLUS, STAGE_C1, STAGE_C2, STAGE_CATR1, STAGE_CATR2, STAGE_CATR_BALANCED, DUAL90, STAGE_GUARD,
  'MA20MA55BigCandleTrailStrategy',
  'MA20MA55ATRChandelierStrategy',
  'MA20MA55BreakoutSwingBullStrategy',
  'MA20MA55LongOnlyStrategy',
  'MA20MA55ShortOnlyStrategy',
  'MA55MA144CrossoverStrategy',
  'MA55MA144LongOnlyStrategy',
  'MA55MA144ShortOnlyStrategy',
  'MA5MA20CrossoverStrategy',
  'MA5MA55CrossoverStrategy',
  'MA20MA60CrossoverStrategy',
]);

const DKX_STRATEGIES = new Set([
  'DKXStrategy',
  'DKXPartialTakeProfitStrategy',
  'DKXFixedTPSLStrategy',
]);

const FLEXIBLE_SIZE_STRATEGIES = new Set([
  'MA55BreakoutStrategy',
  'MA55TouchExitStrategy',
  'MA20MA55CrossoverStrategy',
  'MA20MA55PartialTakeProfitStrategy',
  'DKXStrategy',
  'DKXPartialTakeProfitStrategy',
  'DKXFixedTPSLStrategy',
  'StockMA20MA55LongOnlyStrategy',
  'DualMAFixedTPSLStrategy',
  'MA20MA55RiskRewardStrategy',
  'MA5MA20CrossoverStrategy',
  'MA5MA55CrossoverStrategy',
  'MA20MA60CrossoverStrategy',
]);

export default function StrategyConfigFields({
  strategyType,
  selectedStrategies,
  setSelectedStrategies,
  activateStrategy,
  loading,
  autoOptimize,
  setAutoOptimize,
  children,
}) {
  const ma144ExitStrategy = getMA144ExitStrategy(strategyType);
  const isMA144ReversalStrategy = Boolean(ma144ExitStrategy?.reverses);
  const ma144ExitPeriod = ma144ExitStrategy ? 144 : 55;
  const isMA144SignalStrategy = isFixedMA144Strategy(strategyType);
  const isShortMA144Strategy = ['MA20MA144ShortOnlyStrategy', 'MA20MA144CrossExitShortOnlyStrategy'].includes(strategyType);
  const isLongShortMA144Strategy = ['MA20MA144LongShortStrategy', 'MA20MA144CrossExitLongShortStrategy'].includes(strategyType);
  const isDirectionalMA55Strategy = [
    'MA20MA55LongOnlyStrategy',
    'MA20MA55ShortOnlyStrategy',
    'MA55MA144LongOnlyStrategy',
    'MA55MA144ShortOnlyStrategy',
  ].includes(strategyType);
  const isPointExitStrategy = strategyType === 'MA20MA55PointExitStrategy';
  const isBigCandleTrailStrategy = strategyType === 'MA20MA55BigCandleTrailStrategy';
  const isATRChandelierStrategy = strategyType === 'MA20MA55ATRChandelierStrategy' || strategyType === 'MA20MA55BreakoutSwingBullStrategy';
  const isSwingBullPreset = strategyType === 'MA20MA55BreakoutSwingBullStrategy';
  const entryMode = Form.useWatch('entry_mode') ?? 'breakout';
  const trailMode = Form.useWatch('trail_mode') ?? (isSwingBullPreset ? 'swing' : 'chandelier');
  const isRR3Strategy = strategyType === 'MA20MA55RR3Strategy';
  const isFixedCross = strategyType === FIXED_CROSS_STRATEGY;
  const isDailyMACDStrategy = strategyType === 'MA20MA60DailyMACDStrategy';
  const isFusion = isFusionStrategy(strategyType);
  const evenLots = requiresEvenLots(strategyType);
  const fusionTip = FUSION_STRATEGY_TIPS[strategyType];
  const isDKXStrategy = DKX_STRATEGIES.has(strategyType);
  const isFixedSizeOnly =
    isFusion ||
    isRR3Strategy ||
    isFixedCross ||
    isMA144SignalStrategy ||
    isDirectionalMA55Strategy ||
    isPointExitStrategy ||
    usesStageReentry(strategyType) || strategyType === STAGE_GUARD ||
    isBigCandleTrailStrategy ||
    isATRChandelierStrategy ||
    isDailyMACDStrategy ||
    isMA55144Strategy(strategyType);

  return (
    <>
      <Form.Item label="选择策略（可多选）" required>
        <Select
          id="strategy_selection"
          mode="multiple"
          showSearch
          optionFilterProp="label"
          value={selectedStrategies}
          options={strategyOptions}
          disabled={loading}
          placeholder="至少选择一个策略"
          onChange={names => {
            const added = names.find(name => !selectedStrategies.includes(name));
            setSelectedStrategies(names);
            if (added) activateStrategy(added);
            else if (names.length && !names.includes(strategyType)) activateStrategy(names[0]);
          }}
        />
      </Form.Item>
      {selectedStrategies.length > 1 && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message={`已选 ${selectedStrategies.length} 个策略，将与所选品种或合约逐一组合回测`}
          description="品种、日期、资金、固定手数及开平仓 K 线共用；切换下方策略可分别配置参数。"
        />
      )}
      <Form.Item label="当前策略参数">
        <Select
          id="strategy_editor"
          value={strategyType}
          disabled={loading || !selectedStrategies.length}
          options={strategyOptions.filter(item => selectedStrategies.includes(item.value))}
          onChange={activateStrategy}
        />
      </Form.Item>

      {fusionTip && (
        <Alert
          type="success"
          showIcon
          style={{ marginBottom: 16 }}
          message={fusionTip.title}
          description={fusionTip.desc}
        />
      )}
      {isPointExitStrategy && (
        <>
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 16 }}
            message="金叉做多、死叉做空并反手；触及盈利或亏损点数时全仓平仓"
            description="点数从实际开仓成交价计算，多空对称；止盈止损平仓后等待新的均线交叉。同根K线同时触及两者时按止损优先模拟。"
          />
          <PointExitInputs />
        </>
      )}
      {isFixedCross && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="期货 60 分钟交叉确认，15 分钟行情判断止盈、止损和保本"
          description="金叉找多、死叉找空。反向交叉收盘确认后，下一根可交易 K 线开盘先平旧仓，再检查新方向的入场条件。首单止损价距交叉收盘价符合上限才入场，条件未满足就按新方向继续等。"
        />
      )}
      {isDailyMACDStrategy && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="当前周期20/60交叉＋日线MACD过滤"
          description="均线按所选周期计算：例如60分钟周期使用20根与60根小时K线均线。上穿且已完成日线MACD的DIF>DEA时做多，下穿且DIF<DEA时做空；MACD独立取同合约日线，采用12/26/9，只使用信号确认时已完成的日线；判断金叉或死叉状态，不要求MACD在同一天交叉，也不要求在零轴上方或下方。反向均线交叉先离场，仅MACD同向才反手；未通过过滤的信号不会补开，等待新的均线交叉。收盘确认，按开平仓K线配置执行。"
        />
      )}
      {isDirectionalMA55Strategy && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message={['MA20MA55LongOnlyStrategy', 'MA55MA144LongOnlyStrategy'].includes(strategyType) ? '金叉开多，死叉平多；不做空' : '死叉开空，金叉平空；不做多'}
          description={`使用固定手数，不加仓、不反手；离场后等待同方向的新交叉信号。默认 ${isMA55144Strategy(strategyType) ? 'MA55 / MA144' : 'MA20 / MA55'}，按开仓和平仓 K 线设置执行。`}
        />
      )}
      {strategyType === 'MA55MA144CrossoverStrategy' && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="MA55 上穿 MA144 做多，下穿做空，持仓时反向交叉反手"
          description="默认使用 MA55 / MA144；信号在收盘确认，成交按开平仓 K 线设置执行。"
        />
      )}
      {isMA144SignalStrategy && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message={
            isMA144ReversalStrategy
              ? 'MA20 / MA144 金叉平空开多，死叉平多开空（反手）'
              : isLongShortMA144Strategy
                ? `MA20 / MA144 金叉做多、死叉做空；MA20 / MA${ma144ExitPeriod} 反向交叉离场`
                : isShortMA144Strategy
                  ? `MA20 / MA144 死叉开空，MA20 / MA${ma144ExitPeriod} 金叉离场`
                  : `MA20 / MA144 金叉开多，MA20 / MA${ma144ExitPeriod} 死叉离场`
          }
          description={`${
            isMA144ReversalStrategy
              ? '空仓时金叉开多、死叉开空；持有多单遇死叉时平多并开空，持有空单遇金叉时平空并开多。反手后保持设定的固定手数，不加仓；反手订单按开仓、平仓 K 线设置的较大值等待成交。'
              : isLongShortMA144Strategy
                ? `空仓时金叉开多、死叉开空；多单在 MA20 下穿 MA${ma144ExitPeriod} 时离场，空单在 MA20 上穿 MA${ma144ExitPeriod} 时离场。不加仓，持仓期间只按离场规则处理，不直接反手；平仓成交后等待新的 MA20/144 交叉。`
                : isShortMA144Strategy
                  ? '仅做空，不加仓；离场后等待下一次 MA20 下穿 MA144。'
                  : '仅做多，不加仓；离场后等待下一次 MA20 上穿 MA144。'
          }均线按所选 K 线周期计算，日线下为 ${ma144ExitStrategy ? '20 / 144' : '20 / 55 / 144'} 日均线。信号收盘确认，按开仓 / 平仓 K 线设置等待成交，回测末尾沿用平台平仓规则。`}
        />
      )}

      {children}

      {isMA144SignalStrategy || isDailyMACDStrategy ? null : DUAL_MA_STRATEGIES.has(strategyType) ? (
        <>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="fast_period" label="快线周期">
                <Input type="number" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="slow_period" label="慢线周期">
                <Input type="number" />
              </Form.Item>
            </Col>
          </Row>
          {isFusion && (
            <>
              <Row gutter={12}>
                <Col span={8}><Form.Item name="macd_fast" label="MACD快线"><Input type="number" /></Form.Item></Col>
                <Col span={8}><Form.Item name="macd_slow" label="MACD慢线"><Input type="number" /></Form.Item></Col>
                <Col span={8}><Form.Item name="macd_signal" label="MACD信号"><Input type="number" /></Form.Item></Col>
              </Row>
              <Row gutter={12}>
                <Col span={8}><Form.Item name="sl_mult" label="止损波幅倍数"><Input type="number" step="0.05" /></Form.Item></Col>
                <Col span={8}><Form.Item name="be_r" label="推保本倍数(R)"><Input type="number" step="0.1" /></Form.Item></Col>
                <Col span={8}><Form.Item name="max_reentries" label="补票次数上限"><Input type="number" min={0} step={1} /></Form.Item></Col>
              </Row>
            </>
          )}
          {strategyType === 'MA5MA55CrossoverStrategy' && (
            <Row gutter={16}>
              <Col span={12}>
                <Form.Item name="allow_reverse" label="允许反手" valuePropName="checked" tooltip="开启后：金叉平空开多，死叉平多开空；关闭后：仅平仓不反手">
                  <Switch />
                </Form.Item>
              </Col>
            </Row>
          )}
          {strategyType === 'MA20MA55PartialTakeProfitStrategy' && (
            <Form.Item name="take_profit_points" label="盈利平半仓点数" tooltip="当浮动盈利达到此点数时，平掉一半仓位">
              <Input type="number" />
            </Form.Item>
          )}
          {(strategyType === STAGE_GUARD || usesStageReentry(strategyType)) && (
            <>
              {strategyType===STAGE_PLUS&&<Form.Item name="early_macd" valuePropName="checked" label="C1+ · 空仓时按 MACD 新交叉提前入场"
                extra="可选实验。均线尚反向，MACD 新交叉后下根开盘提前试一次。后续同向均线交叉时，按交叉确认 K 线收盘价虚拟开仓，下根起检查保护，取更紧一侧，不加仓。关闭时只按均线入场，结果与 C1 相同。"><Switch/></Form.Item>}
              {isStageCATR(strategyType) ? <Alert type="info" showIcon message="C-ATR 版 · 按 ATR 动态缩放门槛，仅成本保护或结构止盈后允许重入"
                description="60分钟均线交叉收盘确认，下一根开盘执行。保本与结构启动门槛按入场冻结 ATR14 倍数计算，大 K 线（相对前收含跳空）门槛按当根 ATR14 倍数动态缩放。仅成本保护或结构止盈离场后，原方向仍有效且快线与 MA144 再次同向交叉，可重入一次。报价单位焦煤 0.5、棕榈油 2、其余 1。"
                style={{ marginBottom: 14 }} /> : isStageC(strategyType) ? <Alert type="info" showIcon message="C 版 · 仅成本保护或结构止盈后允许重入"
                description="60分钟均线交叉收盘确认，下一根开盘执行。保护离场后，原方向仍有效且快线与 MA144 再次同向交叉，可重入一次。初始止损或 MACD 保护后等待新的主交叉。无日线过滤。报价单位焦煤 0.5、棕榈油 2、其余 1。"
                style={{ marginBottom: 14 }} /> : strategyType === DUAL90 ? <Alert type="info" showIcon message="60分钟交叉，下一根开盘执行"
                description="按已收盘日线 MA55 斜率过滤。逆势须日线和60分钟均收在方向最强的10%内。首信号被过滤后，同向交叉 MA144 须双强才可独立入场。成本或结构保护出场后允许同向交叉 MA144 重入，每轮最多一次。初始及 MACD 止损后不重入。报价单位焦煤0.5、棕榈油2、其余1。"
                style={{ marginBottom: 14 }} /> : <>
              <Alert type="info" showIcon message="60分钟交叉，下一根开盘反手"
                description="用信号收盘时的 ATR 设置初始止损。保本前 MACD(12,26,9) 反叉取此前三根高低点。达到结构门槛后用最近同向大K线推进止损。默认保护离场后等待新交叉。报价单位默认按焦煤设置。"
                style={{ marginBottom: 14 }} />
              <Form.Item name="reenter_after_stop" valuePropName="checked" label="保护离场后快线与 MA144 同向交叉重入"
                extra="初始止损、MACD 保护、成本保护或结构止盈后，空仓且原均线方向仍有效时，快线（默认 MA20）与 MA144 新金叉做多、新死叉做空。收盘确认，下一根开盘重入，每轮限一次，保护重新计算。">
                <Switch checkedChildren="开启" unCheckedChildren="关闭" />
              </Form.Item></>}
              <Row gutter={12}>
                {[
                  ['atr_period', 'ATR 周期', 1],
                  ['sl_atr', '初始止损 (ATR)', 0.1],
                  ...(usesStageReentry(strategyType) ? [] : [['price_tick', '最小报价单位', 0.1]]),
                  isStageCATR(strategyType) ? ['guard_atr', '保本浮盈 (入场ATR)', 0.1] : ['guard_pct', '保本浮盈 (%)', 0.1],
                  isStageCATR(strategyType) ? ['trail_atr', '结构启动 (入场ATR)', 0.1] : ['trail_activate_pct', '结构启动 (%)', 0.1],
                  isStageCATR(strategyType) ? ['big_atr', '相对前收涨跌幅 (当根ATR)，含跳空', 0.1] : ['big_candle_pct', strategyType === DUAL90 ? '大K线实体 (%)' : '相对前收涨跌幅 (%)，含跳空', 0.1],
                ].map(([key, label, step]) => (
                  <Col span={12} key={key}>
                    <Form.Item name={key} label={label} rules={[{ required: true }]}>
                      <InputNumber step={step} min={key === 'atr_period' ? 1 : 0.0001} style={{ width: '100%' }} />
                    </Form.Item>
                  </Col>
                ))}
              </Row>
            </>
          )}
          {isBigCandleTrailStrategy && (
            <>
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 12 }}
                message="20/55 金叉死叉 + 百分比大阳/大阴线移动止盈"
                description="止损沿用原 20/55 反向交叉平仓反手逻辑；当持仓浮盈达到设定百分比后，做多以最近大阳线低点、做空以最近大阴线高点作为只进不退的移动止盈位，止盈后空仓等待下一次新交叉。"
              />
              <Row gutter={16}>
                <Col span={12}>
                  <Form.Item
                    name="trail_activate_pct"
                    label="激活移动止盈浮盈 (%)"
                    initialValue={5}
                    tooltip="持仓最高浮盈达到开仓均价的该百分比后，启动大阳/大阴线结构移动止盈"
                    rules={[
                      { required: true, message: '请输入激活百分比' },
                      {
                        validator: (_, value) =>
                          value == null || (Number.isFinite(Number(value)) && Number(value) > 0 && Number(value) < 100)
                            ? Promise.resolve()
                            : Promise.reject(new Error('须大于 0 且小于 100')),
                      },
                    ]}
                  >
                    <InputNumber min={0.1} max={99.9} step={0.5} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item
                    name="big_candle_pct"
                    label="大阳/大阴线实体幅度 (%)"
                    initialValue={1.5}
                    tooltip="单根 K 线实体占开盘价百分比达到该阈值时，认定为大阳线（多）或大阴线（空）"
                    rules={[
                      { required: true, message: '请输入实体幅度百分比' },
                      {
                        validator: (_, value) =>
                          value == null || (Number.isFinite(Number(value)) && Number(value) > 0 && Number(value) < 100)
                            ? Promise.resolve()
                            : Promise.reject(new Error('须大于 0 且小于 100')),
                      },
                    ]}
                  >
                    <InputNumber min={0.1} max={99.9} step={0.1} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
              </Row>
              <Form.Item
                name="breakeven_floor"
                label="激活后保本底线"
                valuePropName="checked"
                initialValue
                extra="开启后，浮盈触发移动止盈时，止盈位至少不低于开仓成本价，防止首根大阳/大阴线位于成本外侧。"
              >
                <Switch checkedChildren="开启" unCheckedChildren="关闭" />
              </Form.Item>
            </>
          )}
          {isATRChandelierStrategy && (
            <>
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 12 }}
                message={isSwingBullPreset ? '20/55 破12 + 启1R 顺向K线高低点外扩' : '20/55 顺势突破 + 限追 + 激活式 ATR 吊灯'}
                description="开仓当根即挂初始 ATR 硬止损；浮盈达到启动 R 倍数后开启移动止盈（只朝有利方向收紧，不封顶），离场后空仓等待下一次新信号。"
              />
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="entry_mode" label="入场模式">
                    <Select>
                      <Option value="breakout">顺势突破</Option>
                      <Option value="crossover">均线交叉</Option>
                    </Select>
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="atr_period" label="ATR 周期" rules={[{ required: true, message: '请输入 ATR 周期' }]}>
                    <InputNumber min={1} precision={0} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
              </Row>
              <Row gutter={12}>
                {entryMode !== 'crossover' && (
                  <Col span={12}>
                    <Form.Item name="breakout_bars" label="突破回看根数" rules={[{ required: true, message: '请输入根数' }]}>
                      <InputNumber min={1} precision={0} style={{ width: '100%' }} />
                    </Form.Item>
                  </Col>
                )}
                <Col span={entryMode !== 'crossover' ? 12 : 24}>
                  <Form.Item name="max_dist_atr" label="限追距离 (ATR)" tooltip="0 表示不限制信号收盘距慢均线的距离" rules={[{ required: true, message: '请输入倍数' }]}>
                    <InputNumber min={0} step={0.1} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
              </Row>
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="sl_atr" label="初始止损 (ATR)" rules={[{ required: true, message: '请输入倍数' }]}>
                    <InputNumber min={0.1} step={0.1} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="activate_r" label="启动移动止盈 (R)" tooltip="0 表示开仓后立即启动移动止盈" rules={[{ required: true, message: '请输入倍数' }]}>
                    <InputNumber min={0} step={0.1} style={{ width: '100%' }} />
                  </Form.Item>
                </Col>
              </Row>
              <Row gutter={12}>
                <Col span={12}>
                  <Form.Item name="trail_mode" label="移动止盈模式">
                    <Select>
                      <Option value="chandelier">ATR 吊灯</Option>
                      <Option value="swing">高低点外扩</Option>
                    </Select>
                  </Form.Item>
                </Col>
                {trailMode === 'chandelier' ? (
                  <Col span={12}>
                    <Form.Item name="trail_atr" label="吊灯回撤 (ATR)" rules={[{ required: true, message: '请输入倍数' }]}>
                      <InputNumber min={0.1} step={0.1} style={{ width: '100%' }} />
                    </Form.Item>
                  </Col>
                ) : (
                  <Col span={12}>
                    <Form.Item name="swing_bars" label="高低点回看根数" rules={[{ required: true, message: '请输入根数' }]}>
                      <InputNumber min={1} precision={0} style={{ width: '100%' }} />
                    </Form.Item>
                  </Col>
                )}
              </Row>
              {trailMode === 'swing' && (
                <>
                  <Row gutter={12}>
                    <Col span={12}>
                      <Form.Item name="swing_buffer_mode" label="外扩缓冲单位">
                        <Select>
                          <Option value="atr">ATR 倍数</Option>
                          <Option value="pct">百分比 (%)</Option>
                          <Option value="points">固定点数</Option>
                        </Select>
                      </Form.Item>
                    </Col>
                    <Col span={12}>
                      <Form.Item name="swing_buffer_value" label="外扩缓冲值" rules={[{ required: true, message: '请输入缓冲值' }]}>
                        <InputNumber min={0} step={0.1} style={{ width: '100%' }} />
                      </Form.Item>
                    </Col>
                  </Row>
                  <Row gutter={12}>
                    <Col span={12}>
                      <Form.Item name="swing_trend_bar_only" label="仅顺向K线抬升" valuePropName="checked">
                        <Switch checkedChildren="开启" unCheckedChildren="关闭" />
                      </Form.Item>
                    </Col>
                    <Col span={12}>
                      <Form.Item name="swing_min_body_atr" label="最小实体 (ATR)" tooltip="0 表示不限制顺向 K 线实体大小" rules={[{ required: true, message: '请输入倍数' }]}>
                        <InputNumber min={0} step={0.1} style={{ width: '100%' }} />
                      </Form.Item>
                    </Col>
                  </Row>
                </>
              )}
            </>
          )}
          {(isRR3Strategy || strategyType === 'MA20MA55RiskRewardStrategy') && <RiskRewardInputs isRR3Strategy={isRR3Strategy} />}
          {isFixedCross && (
            <>
              <Row gutter={16}>
                {[
                  ['stop_loss_points', '首单止损（点）'],
                  ['reentry_stop_loss_points', '回补止损（点）'],
                  ['max_cross_stop_distance', '止损价距交叉价上限（点）'],
                  ['be_r', '推保本（浮盈超过 R）'],
                  ['risk_reward_ratio', '止盈（R）'],
                ].map(([name, label]) => (
                  <Col span={12} key={name}>
                    <Form.Item name={name} label={label} validateTrigger="onBlur"
                      initialValue={name === 'reentry_stop_loss_points' ? defaultReentryStop : undefined}
                      rules={[{ required: true, message: '请输入数值' }, {
                        validator: (_, value) => value == null || (Number.isFinite(value) && value > 0)
                          ? Promise.resolve() : Promise.reject(new Error('数值须大于 0')),
                      }]}>
                      <InputNumber style={{ width: '100%' }} />
                    </Form.Item>
                  </Col>
                ))}
              </Row>
              <Form.Item name="reenter_after_stop" label="首单硬止损后按均线回补" valuePropName="checked" initialValue={false}
                extra="同一次交叉内，从止损后的下一根完整 K 线开始，触碰快线、慢线各可回补一次。同根都碰到时先用快线。保本和止盈按每笔自己的止损距离计算。">
                <Switch checkedChildren="开启" unCheckedChildren="关闭" />
              </Form.Item>
            </>
          )}
          {strategyType === 'DualMAFixedTPSLStrategy' && (
            <>
              <Row gutter={16}>
                <Col span={12}>
                  <Form.Item name="ma_type" label="均线类型">
                    <Select>
                      <Option value="SMA">简单均线 (SMA)</Option>
                      <Option value="EMA">指数均线 (EMA)</Option>
                    </Select>
                  </Form.Item>
                </Col>
              </Row>
              <Row gutter={16}>
                <Col span={12}>
                  <Form.Item name="tp_mode" label="止盈模式">
                    <Select>
                      <Option value="points">固定点数</Option>
                      <Option value="percent">百分比 (%)</Option>
                    </Select>
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="tp_value" label="止盈数值">
                    <Input type="number" step="0.1" />
                  </Form.Item>
                </Col>
              </Row>
              <Row gutter={16}>
                <Col span={12}>
                  <Form.Item name="sl_mode" label="止损模式">
                    <Select>
                      <Option value="points">固定点数</Option>
                      <Option value="percent">百分比 (%)</Option>
                    </Select>
                  </Form.Item>
                </Col>
                <Col span={12}>
                  <Form.Item name="sl_value" label="止损数值">
                    <Input type="number" step="0.1" />
                  </Form.Item>
                </Col>
              </Row>
            </>
          )}
        </>
      ) : isDKXStrategy ? (
        <>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="dkx_period" label="DKX周期" tooltip="通常为20">
                <Input type="number" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="dkx_ma_period" label="MADKX周期" tooltip="通常为10">
                <Input type="number" />
              </Form.Item>
            </Col>
          </Row>
          {strategyType === 'DKXPartialTakeProfitStrategy' && (
            <Form.Item name="take_profit_points" label="盈利平半仓点数" tooltip="当浮动盈利达到此点数时，平掉一半仓位">
              <Input type="number" />
            </Form.Item>
          )}
          {strategyType === 'DKXFixedTPSLStrategy' && (
            <Row gutter={16}>
              <Col span={12}>
                <Form.Item name="take_profit_points" label="止盈点数">
                  <Input type="number" />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="stop_loss_points" label="止损点数">
                  <Input type="number" />
                </Form.Item>
              </Col>
            </Row>
          )}
        </>
      ) : (
        <>
          <Form.Item name="ma_period" label="突破均线周期">
            <Input type="number" />
          </Form.Item>
          {strategyType === 'MA55BreakoutStrategy' && (
            <Row gutter={16}>
              <Col span={8}>
                <Form.Item name="macd_fast" label="MACD快">
                  <Input type="number" />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="macd_slow" label="MACD慢">
                  <Input type="number" />
                </Form.Item>
              </Col>
              <Col span={8}>
                <Form.Item name="macd_signal" label="MACD信">
                  <Input type="number" />
                </Form.Item>
              </Col>
            </Row>
          )}
        </>
      )}

      <Form.Item
        noStyle
        shouldUpdate={(prevValues, currentValues) => prevValues.size_mode !== currentValues.size_mode}
      >
        {({ getFieldValue }) => {
          const sizeMode = getFieldValue('size_mode');
          if (
            (strategyType === 'TrendFollowingStrategy' || !sizeMode || sizeMode === 'atr_risk') &&
            !isFusion &&
            !isRR3Strategy &&
            !isFixedCross &&
            strategyType !== 'MA20MA55RiskRewardStrategy' &&
            !isMA144SignalStrategy &&
            !isDirectionalMA55Strategy &&
            !isDailyMACDStrategy &&
            !isMA55144Strategy(strategyType)
          ) {
            return (
              <Form.Item name="atr_multiplier" label="ATR止损倍数">
                <Input type="number" step="0.1" />
              </Form.Item>
            );
          }
          return null;
        }}
      </Form.Item>

      {isFixedSizeOnly ? (
        <Form.Item
          name="fixed_size"
          label="固定手数 (手)"
          initialValue={DEFAULT_FIXED_LOTS}
          validateTrigger="onBlur"
          extra={evenLots ? '输入偶数手（至少 2 手），以便精确减半。' : undefined}
          rules={[
            { required: true, message: '请输入固定手数' },
            {
              validator: (_, value) => {
                const error = fixedLotError(strategyType, value);
                return error ? Promise.reject(new Error(error)) : Promise.resolve();
              },
            },
          ]}
        >
          <Input type="number" min={evenLots ? 2 : 1} step={evenLots ? 2 : 1} />
        </Form.Item>
      ) : FLEXIBLE_SIZE_STRATEGIES.has(strategyType) ? (
        <>
          <Form.Item name="size_mode" label="开仓模式" initialValue="fixed">
            <Radio.Group>
              <Radio value="fixed">固定手数</Radio>
              <Radio value="equity_percent">固定资金比例</Radio>
              <Radio value="atr_risk">ATR风险</Radio>
            </Radio.Group>
          </Form.Item>
          <Form.Item
            noStyle
            shouldUpdate={(prevValues, currentValues) => prevValues.size_mode !== currentValues.size_mode}
          >
            {({ getFieldValue }) => {
              const mode = getFieldValue('size_mode');
              if (mode === 'fixed') {
                return (
                  <Form.Item name="fixed_size" label="固定手数 (手)" initialValue={DEFAULT_FIXED_LOTS}>
                    <Input type="number" />
                  </Form.Item>
                );
              }
              if (mode === 'equity_percent') {
                return (
                  <Form.Item name="equity_percent" label="资金比例 (0.1=10%)" initialValue={0.1}>
                    <Input type="number" step="0.1" max="1.0" min="0.01" />
                  </Form.Item>
                );
              }
              return (
                <Form.Item name="risk_per_trade" label="单笔风险系数 (0.02=2%)" initialValue={0.02}>
                  <Input type="number" step="0.01" />
                </Form.Item>
              );
            }}
          </Form.Item>
        </>
      ) : (
        <Form.Item name="risk_per_trade" label="单笔风险系数 (0.02=2%)">
          <Input type="number" step="0.01" />
        </Form.Item>
      )}

      <Form.Item name="margin_rate" label="保证金率 (0.1=10%)" initialValue={0.12}>
        <Input type="number" step="0.01" max={1} min={0.01} />
      </Form.Item>

      <Row gutter={10}>
        <Col xs={24} md={8}><Form.Item name="commission_percent" label="单边手续费率 (%)" initialValue={0.01}>
          <InputNumber min={0} max={100} step={0.01} style={{ width: '100%' }} />
        </Form.Item></Col>
        <Col xs={24} md={8}><Form.Item name="commission_per_lot" label="单边固定费 (元/手)" initialValue={0}
          tooltip="成交额比例手续费与每手固定费相加。仅按手收费时，把手续费率设为 0。">
          <InputNumber min={0} step={0.1} style={{ width: '100%' }} />
        </Form.Item></Col>
        <Col xs={24} md={8}><Form.Item name="slippage_percent" label="滑点率 (%)" initialValue={0}
          tooltip="买入向上、卖出向下调整，成交价受 K 线高低和委托限价约束。">
          <InputNumber min={0} max={100} step={0.01} style={{ width: '100%' }} />
        </Form.Item></Col>
      </Row>

      <Form.Item name="contract_multiplier" label="合约乘数" hidden>
        <Input type="number" />
      </Form.Item>
      {!usesStageReentry(strategyType) && strategyType !== STAGE_GUARD && !isRR3Strategy && !isATRChandelierStrategy && strategyType !== 'MA20MA55RiskRewardStrategy' && <Form.Item name="atr_period" hidden><Input /></Form.Item>}

      <Form.Item label="自动优化 + 样本外验证" tooltip="按时间切分，前约 70% 选参数，后约 30% 独立对比原参数和候选参数。全区间原报告保留。">
        <Switch checked={OPTIMIZABLE_STRATEGIES.has(strategyType) && autoOptimize} onChange={setAutoOptimize} disabled={!OPTIMIZABLE_STRATEGIES.has(strategyType)} />
      </Form.Item>
    </>
  );
}
