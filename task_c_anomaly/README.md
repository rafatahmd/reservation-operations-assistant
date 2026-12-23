# Task C: anomaly detection

Scores each booking by how unusual its activity is, and explains why. It ranks bookings for a person to review. **It is not a fraud detector, and it can't be validated as one:** the data is synthetic and has no labels.

## Setup
From the project root. This task doesn't need Tasks A or B:
```
python3 -m venv .venv
.venv/bin/pip install -r task_c_anomaly/requirements.lock
```

## Try it and test it
```
.venv/bin/python -m task_c_anomaly inspect            # what the data looks like
.venv/bin/python -m task_c_anomaly top -n 10          # most unusual bookings, with reasons
.venv/bin/python -m task_c_anomaly score BK-000581    # one booking (--json for full output)
.venv/bin/python -m task_c_anomaly eval               # saved in evaluation/results.json
.venv/bin/python -m pytest task_c_anomaly             # 21 tests
```

## What the data shows
1,000 bookings from 246 customers, usually about 4 each.
- **Fares hold no outliers.** They follow BDT 795 + 78 per km, and all fall between 0.63 and 1.37 times that.
- **Timing holds no signal.** Pickups are spread evenly over 24 hours, and every booking was made at least 25 hours ahead. Neither is used.
- **Change and cancellation counts are unrelated** (correlation -0.01), so no combined pattern stands out.
- **87 records contradict themselves:** marked refunded but not cancelled. They are shown beside the score, never added to it, because that looks like a data problem and not customer behaviour.

## Method
For each feature: how rare is a value at least this high?
```
points = -log10(share of reference bookings at least this extreme)     1 in 10 -> 1    1 in 100 -> 2
score  = sum of points          review: 1.3 or more (1 in 20)          high: 2.0 or more (1 in 100)
```

| Feature | Earns points from |
|---|---|
| Number of changes | 3 |
| Cancellation requests | 2 |
| Bookings by the same customer within 7 days | 3 |
| Share of the customer's past trips cancelled | 50%, with at least 3 finished trips |
| Fare against the usual price for the distance | about 2 times higher or lower |

The minimums stop ordinary variation from adding up to a flag. They are judgement calls.

**Why this method**
- No labels, so supervised learning isn't possible.
- The data has little structure for a complex model to find, and reviewers need a reason they can check.
- Isolation Forest was tested as a comparison and gives no reasons.

**Sample output**
```
BK-000581  score 2.91  HIGH
    +1.50  2 cancellation requests; only 3.2% of reference bookings are this high
    +1.41  67% of this customer's past trips were cancelled; only 3.9% of ... are this high
```
Over all bookings: 9 high, 68 review, 923 normal.

## Leakage and bias
- **Final status and payment status are not scored for the booking itself.** They are only known afterwards.
- **History looks backwards only.** An earlier trip counts as cancelled only once its pickup time has passed. A test confirms later bookings never change an earlier score.
- **One possible leak remains.** `change_count` and `cancel_request_count` have no dates, so they may include activity from after the moment you would want to score.
- **Account type, city and channel are not used.** Flag rates by account type are similar: individual 7.5%, corporate 8.3%, VIP 8.5%. The groups are too small to rule out bias.

## Evaluation
**Time split:** learned from the oldest 700 bookings, then scored the newest 300. Flagged: 6.4% of old, 8.0% of new.

**Threshold:** chosen for its meaning (1 in 20) and a manageable workload.

| Review threshold | 1.0 | **1.3** | 1.6 | 2.0 |
|---|---|---|---|---|
| New bookings flagged | 14.7% | **8.0%** | 3.3% | 2.0% |

**Planted anomalies:** one feature changed in 100 ordinary bookings.

| Planted | This method | Isolation Forest |
|---|---|---|
| 4 / 8 changes | 100% / 100% | 37% / 49% |
| 2 / 4 cancellation requests | 100% / 100% | 62% / 100% |
| 3 / 6 bookings in 7 days | 100% / 100% | 62% / 62% |
| Fare 3 times too high | 100% | 34% |
| Fare 1.6 times too high | **0%** | 34% |
| 60% of past trips cancelled | **0%** | 100% |

**Don't read the 100% figures as accuracy.** I planted the same kinds of anomaly the method was designed to look for, so they show that it works as designed, not that it finds real fraud. The two 0% rows are deliberate limits: neither signal is rare enough to flag alone, though each can add to a score. Both methods were set to flag the same share of the old bookings.

**False positives and negatives.** Without labels neither rate can be measured. Likely false positives are travellers whose plans really changed, and assistants booking for several people. Likely misses are patterns spread over several customer accounts, small fare changes, and new customers.

## A failure and how it was fixed
**Symptom:** the first version flagged 7.6% of old bookings but 10.7% of new ones, and corporate accounts more than individuals (11.1% against 7.7%).

**Diagnosis:** the extra flags came from the cancellation ratio. It needs 3 finished trips, which 15% of older bookings had, against 57% of newer ones. Its rarity was measured against all bookings, so simply having a history looked unusual.

**Fix:** compare the ratio only with customers who also have enough history. The rates moved to 6.4% and 8.0%, and corporate accounts to 8.3%.

## In production
- **Get labels:** record each reviewer's decision, then measure how many flags were worth reviewing.
- **Monitor:** the flag rate, the reasons given, the share of flags reviewers confirm, and drift. `psi()` compares old and new data, and above 0.25 means a large shift. It is at most 0.06 here.
- **Refit** on recent data on a schedule. For now the model is refitted on every run, which takes well under a second.
- **Never act automatically.** A flag should only send a booking to a person.
