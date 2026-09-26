/** Run the pinned upstream backtest core on warehouse candles, without news judgments. */
import { readFileSync, writeFileSync } from "node:fs";
import { backtest } from "../projects/spykoninho__trading-bot-jev/src/backtest.ts";
import { config } from "../projects/spykoninho__trading-bot-jev/src/config.ts";

const [input, output, commit] = process.argv.slice(2);
if (!input || !output || !commit) throw new Error("usage: run_spykoninho.ts input.json output.json source-commit");
const data = JSON.parse(readFileSync(input, "utf8"));
const symbols = Object.keys(data.series);
if (!symbols.length || !data.series[symbols[0]]?.length) throw new Error("empty candle series");
const expectedTimes = data.series[symbols[0]].map((c: { time: number }) => c.time);
for (const symbol of symbols) {
  const candles = data.series[symbol];
  if (candles.length !== expectedTimes.length) throw new Error(`${symbol}: unequal candle count`);
  candles.forEach((c: { time: number; open: number; high: number; low: number; close: number }, i: number) => {
    if (c.time !== expectedTimes[i] || (i && c.time - expectedTimes[i - 1] !== 14_400_000))
      throw new Error(`${symbol}: misaligned or discontinuous 4h candles at ${i}`);
    if (![c.open, c.high, c.low, c.close].every((value) => Number.isFinite(value) && value > 0)
        || c.low > Math.min(c.open, c.close) || c.high < Math.max(c.open, c.close))
      throw new Error(`${symbol}: invalid OHLC at ${i}`);
  });
}
const result = backtest(data.series, config, []);
const annual: Record<string, { start: string; end: string; strategy_return: number; hold_return: number }> = {};
let previousStrategy = config.startCash;
let previousHold = config.startCash;
// Upstream `times` are next-bar opens, while each equity point uses that bar's close.
const valuationTimes = result.times.map((time) => time + 4 * 60 * 60 * 1000);
for (const year of [...new Set(valuationTimes.map((time) => new Date(time).getUTCFullYear()))]) {
  const positions = valuationTimes.map((time, i) => ({ year: new Date(time).getUTCFullYear(), i }))
    .filter((item) => item.year === year);
  const first = positions[0]!.i;
  const last = positions.at(-1)!.i;
  const endStrategy = result.strategy[last]!;
  const endHold = result.hold[last]!;
  annual[String(year)] = {
    start: new Date(valuationTimes[first]!).toISOString(),
    end: new Date(valuationTimes[last]!).toISOString(),
    strategy_return: endStrategy / previousStrategy - 1,
    hold_return: endHold / previousHold - 1,
  };
  previousStrategy = endStrategy;
  previousHold = endHold;
}
const payload = {
  project: "Spykoninho/trading-bot-jev",
  commit,
  source: data.source_root,
  start: data.start,
  end: data.end,
  symbols: Object.keys(data.series),
  four_hour_bars_per_symbol: Object.values(data.series)[0]?.length,
  evaluation_start: valuationTimes.length ? new Date(valuationTimes[0]!).toISOString() : null,
  evaluation_end: valuationTimes.length ? new Date(valuationTimes.at(-1)!).toISOString() : null,
  valuation_time_semantics: "Equity values are measured at the close of each 4h bar; source BacktestResult.times label that bar's open.",
  evaluation_bars: result.times.length,
  jev_judgments: 0,
  note: "Native trend strategy replay with no archived point-in-time news, so this does not measure Jev's news contribution. Warehouse legacy USDT candles proxy Bitvavo USDC markets.",
  assumptions: { fee_fraction: config.fee, slippage_bps: config.slippageBps,
    execution_delay_minutes: data.execution_delay_minutes ?? 0,
    start_cash: config.startCash, strategy: config.strategy },
  stats: result.stats,
  annual,
  ending_equity: result.strategy.at(-1) ?? null,
  ending_hold: result.hold.at(-1) ?? null,
  trade_count: result.trades.length,
  first_trade: result.trades[0] ?? null,
  last_trade: result.trades.at(-1) ?? null,
};
writeFileSync(output, JSON.stringify(payload, null, 2));
console.log(JSON.stringify(payload, null, 2));
