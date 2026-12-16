// Money/number formatting pins (issue #74 follow-up). Zero dependencies:
// plain Node test runner — CI runs `node --test tests/` in frontend/solar-next.
import test from "node:test";
import assert from "node:assert/strict";
import {fmtMoney, fmtNum} from "../app/shared/format.js";
import {noticeView} from "../app/assistant/messages.js";

// --- fmtMoney: lang undefined is a deliberate vi-VN fallback (PR #41) ---

test("fmtMoney with lang en shows the explicit VND code", () => {
    assert.match(fmtMoney(1234, "en"), /VND/);
    assert.match(fmtMoney(1234567, "en"), /1,234,567/);
});

test("fmtMoney with lang vi keeps the Vietnamese convention", () => {
    assert.match(fmtMoney(1234, "vi"), /1\.234/);
    assert.match(fmtMoney(1234, "vi"), /₫|đ/);
});

test("fmtMoney with undefined lang falls back to vi-VN with đ", () => {
    assert.ok(fmtMoney(1234).endsWith("đ"));
});

test("fmtMoney renders an em dash for non-finite values", () => {
    assert.equal(fmtMoney(NaN, "en"), "—");
    assert.equal(fmtMoney(undefined, "en"), "—");
    assert.equal(fmtMoney(undefined), "—");
});

// --- fmtNum: its default lang is "en" — the mirror-image foot-gun ---

test("fmtNum defaults to en-GB grouping", () => {
    assert.equal(fmtNum(1234), "1,234");
    assert.equal(fmtNum(1234.56), "1,234.6");
});

test("fmtNum with lang vi uses vi-VN grouping", () => {
    assert.equal(fmtNum(1234.56, "vi"), "1.234,6");
});

test("fmtNum renders an em dash for non-finite values", () => {
    assert.equal(fmtNum(NaN), "—");
});

// --- noticeView: the actual #74 regression path ---

const bill = {id: "b1", kind: "bill_high", data: {proj: 1234567, last: 1000000, pct: 23}};
const tier = {id: "t1", kind: "tier_ahead", data: {tier: "4", cur_price: 3500, price: 4200, to_next_kwh: 120, days_left: 5}};

test("noticeView en never renders the vi-VN đ fallback (#74)", () => {
    for (const notice of [bill, tier]) {
        const view = noticeView(notice, "en");
        for (const text of Object.values(view)) {
            if (typeof text === "string") assert.ok(!text.includes("đ"), text);
        }
    }
    assert.match(noticeView(bill, "en").title, /VND/);
    assert.match(noticeView(tier, "en").detail, /VND/);
});

test("noticeView vi keeps the đ convention", () => {
    assert.match(noticeView(bill, "vi").title, /đ/);
    assert.match(noticeView(tier, "vi").detail, /đ/);
});
