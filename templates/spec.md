# <id>: <title>

## Goal
<What to build or fix, in 2-4 sentences. Why it exists, if that affects choices.>

## Files
- Change: `<path>` (<what>)
- Create: `<path>`
- Don't touch: the acceptance tests (`<test file>`), anything not listed.

## Interface
<Exact signatures / CLI / schema. Data formats with units, casing, types, ordering, None/empty handling.>

## Example calls
    <call>   # <exact result>
    <call>   # <raises X>

## How other code uses it
<Callers and the exact form they pass/expect (e.g. "callers insert uppercase keys into DISCOUNTS"). State every assumption the worker could otherwise guess.>

## Edge cases and errors
- <case> -> <behaviour>

## Test command
    <cmd>
