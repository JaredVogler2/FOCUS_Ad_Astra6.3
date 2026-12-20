# Interrupted DEC-34 study

A clean [995cec8](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/commit/995cec88dd5127d4898a3bdc6a957c16dda87f01) ran the demo and a five-aircraft template under both purposes, 30 and 60 seconds, 3 and 10 moves, and 0 and 2 delay repairs. These 32 cells deliberately exercise recovery. The separate production rotation requires 2,160 cells.

The [driver](rehearse.py) stopped its own newly launched synthetic measurement process after the first committed result. The process exited on signal 9. No aggregate appeared. A retry with flat rates instead of owner rates was rejected with exit 2. Using the original arguments recovered [the complete first cell](first.json), including the original timing, with no repeated solve. The affected cut was readmitted and the remaining 31 trials finished.

The [resumed study](resumed.json) and a [fresh in-memory run](fresh.json) agreed for every ordered configuration on all 22 [comparison fields](proof.json), including snapshot and decision digests, priced penalty fractions, unknown lines, duty costs and validation counts. Every run hit its move limit. The 64 FINAL receipts had all 15 groups with zero violations and zero required skips. The elapsed intervals of the interrupted attempt stop at the last committed observation. They exclude time when no process was running and the unobserved tail. They do not measure throughput. The small cohort returned `INSUFFICIENT_FLEET_VARIETY` for both purposes. No policy recommendation follows.

To reproduce, use the locked verification environment at the tested revision and a new private directory, running the driver from the current `focus-app/`. The driver sets the Python hash seed to 42. It can only target the pinned clean checkout and the process it starts.

```sh
python evidence/30/budget_recovery/rehearse.py "$clean/focus-app" "$new" > "$new-proof.json"
python -m pytest -q --tb=short evidence/30/budget_recovery
```

The seven offline checks include six negative cases against copies of the recovered history.
