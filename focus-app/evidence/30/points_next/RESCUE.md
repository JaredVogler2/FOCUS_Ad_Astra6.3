# Can the cheaper forecast run without the new restrictions?

**Yes.** On the original unrestricted snapshot the normal FOCUS repair solver reconstructed all 1,592 suggested phase bookings from the [AC experiment](IMPACT.md). The candidate passed independent FINAL validation on the original source. The canonical comparison preferred it on controllable cost. This demonstrates a missed planning opportunity on a deliberately congested synthetic fixture. The team earns no economic points for delaying either repair.

| Conditional forecast | Projected fleet cost |
| --- | ---: |
| Original unrestricted two-pass solve | $17,812,191.40 |
| Test with repairs A and C held until shift 2 | $16,836,342.13 |
| Same decisions rebuilt on the unrestricted cut | $16,836,342.13 |
| Reduction relative to the original | **$975,849.27 (5.48%)** |

All 50 aircraft and 728 jobs remained in scope. Monetary comparisons use exact fractional cents before rounding for display. The two-pass solves disabled improvement moves and delay repairs. This test establishes a better feasible forecast within that experiment. It gives no global optimality guarantee or measured factory savings.

## How the replay protects the original cut

1. [Rebuild](rescue.py) the original and AC captures from the same synthetic rows. Verify that all original job availability fields are empty and that the AC input adds two floors. Reproduce both decision digests and independent proof hashes from [impact.json](impact.json).
2. Check a negative control. The original validator rejects the AC candidate directly for mismatched snapshot and identity.
3. Transfer proposed start times, shifts and crews as ordinary repair hints. Supply no defended commitments. Build a fresh engine context on the original snapshot. FOCUS rechecks eligibility, books duties and regenerates the candidate using the original snapshot identities.
4. Require every hint to survive. Match the AC decision digest, all bookings, delivery outcomes and complete objective key. The repaired candidate has its own candidate and validation hashes. Check the normal PATH and FINAL receipts and repeat FINAL from fresh validation inputs. All required checks ran with zero violations and zero required skips. The commitment check was vacuous because this initial fixture had no accepted predecessor plan.
5. Use the standard objective comparison in both directions. The first difference was lower controllable cost. No team score, issued plan or operational history changed.

[Recorded evidence](rescue.json) covers 2,755 assignment segments, 4,576 duties and 3,286 graph edges. The full experiment took 19.88 seconds and peaked at 179 MiB on the 4-vCPU, 16-GiB runner. The repair solve alone took 2.93 seconds. The experiment uses the same fixed internal accounting clock as the impact study. It exercises conditional forecasts offline and omits publication, SQL Server and dashboards. This result does not establish full-scale timing.

## Reproduce

Run from the application directory in the project environment. The tests independently reprice all 50 lines from the original receipt and the AC finish changes.

```sh
python -m evidence.30.points_next.rescue > /tmp/rescue.json
python -m pytest -q evidence/30/points_next/test_rescue.py
```
