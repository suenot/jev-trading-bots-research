/** Check that changing future candles cannot change earlier fills or equity. */
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { backtest } from "../projects/spykoninho__trading-bot-jev/src/backtest.ts";
import { config } from "../projects/spykoninho__trading-bot-jev/src/config.ts";

const [input, output] = process.argv.slice(2);
if (!input || !output) throw new Error("usage: audit_spykoninho_causality.ts input.json output.json");
const { series } = JSON.parse(readFileSync(input, "utf8"));
const symbols = Object.keys(series);
assert.ok(symbols.length > 0);
const length = series[symbols[0]].length;
for (const symbol of symbols) {
  assert.equal(series[symbol].length, length);
  for (let i = 0; i < length; i++) {
    assert.equal(series[symbol][i].time, series[symbols[0]][i].time);
    if (i) assert.equal(series[symbol][i].time - series[symbol][i - 1].time, 14_400_000);
  }
}
const full = backtest(series, config, []);
const cutoffs = [...new Set([800, 1200, 2000, 3200, 4400, 5600, length - 1])]
  .filter((value) => value > 400 && value < length);
const checks = [];
for (const cutoff of cutoffs) {
  const prefix = Object.fromEntries(symbols.map((symbol) => [symbol, series[symbol].slice(0, cutoff)]));
  const shortened = backtest(prefix, config, []);
  const earlier = shortened.times.length;
  assert.ok(earlier > 0);
  assert.deepEqual(shortened.times, full.times.slice(0, earlier));
  assert.deepEqual(shortened.strategy, full.strategy.slice(0, earlier));
  assert.deepEqual(shortened.hold, full.hold.slice(0, earlier));
  const lastFillTime = shortened.times.at(-1);
  assert.deepEqual(shortened.trades, full.trades.filter((trade) => Date.parse(trade.time) <= lastFillTime));

  const changedFuture = Object.fromEntries(symbols.map((symbol) => [symbol,
    series[symbol].map((candle, i) => i < cutoff ? candle : {
      ...candle, open: candle.open * 7, high: candle.high * 7,
      low: candle.low * 7, close: candle.close * 7,
    })]));
  const disturbed = backtest(changedFuture, config, []);
  assert.deepEqual(disturbed.times.slice(0, earlier), shortened.times);
  assert.deepEqual(disturbed.strategy.slice(0, earlier), shortened.strategy);
  assert.deepEqual(disturbed.hold.slice(0, earlier), shortened.hold);
  assert.deepEqual(disturbed.trades.filter((trade) => Date.parse(trade.time) <= lastFillTime), shortened.trades);
  checks.push({ cutoff_bars: cutoff, compared_equity_points: earlier,
    trades_through_cutoff: shortened.trades.length, unchanged_with_future_mutation: true });
}
const report = {
  source: input,
  symbols,
  input_bars: length,
  source_time_semantics: "The upstream result times mark next-bar opens, although corresponding equity uses that bar's close.",
  checks,
  conclusion: "For these inputs and cutoffs, changing or removing later candles did not change earlier fills or equity.",
};
writeFileSync(output, JSON.stringify(report, null, 2));
console.log(JSON.stringify({ symbols, input_bars: length, cutoffs_checked: checks.length }));
