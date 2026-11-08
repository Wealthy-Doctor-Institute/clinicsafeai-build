# De-identification benchmark

Corpus: synthetic corpus, n=40, seed=7. Threshold: 0.3. Mode: safe_harbor.

| Detection engines | Verifier | Entity recall (strict) | Char recall | Char precision | Leaks | Notes with a leak | Of those, sent to review | Review rate | ms/note |
|---|---|---|---|---|---|---|---|---|---|
| rules | rules | 81.8% | 82.8% | 98.4% | 93 | 40 | 10 | 25% | 48 |
| rules+spacy | rules | 96.1% | 97.4% | 89.5% | 20 | 20 | 10 | 25% | 43 |
| rules+gliner2 | rules | 97.3% | 99.1% | 94.0% | 14 | 14 | 10 | 25% | 476 |
| rules+nvidia | rules | 94.9% | 97.5% | 96.9% | 26 | 24 | 21 | 57% | 1,165 |
| rules+openmed | rules | 95.9% | 96.7% | 96.7% | 21 | 21 | 10 | 25% | 260 |
| rules+gliner2+openmed | rules | 97.6% | 99.1% | 92.2% | 12 | 12 | 10 | 25% | 1,273 |
| rules+gliner2 | openmed | 97.3% | 99.1% | 94.0% | 14 | 14 | 10 | 30% | 676 |

Strict recall by entity type

| Type | rules | rules+spacy | rules+gliner2 | rules+nvidia | rules+openmed | rules+gliner2+openmed | rules+gliner2 / verify openmed |
|---|---|---|---|---|---|---|---|
| ACCOUNT | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| AGE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| CITY | 53% | 97% | 100% | 97% | 100% | 100% | 100% |
| DATE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| DEVICE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| DOCTOR | 98% | 100% | 98% | 98% | 98% | 98% | 98% |
| EMAIL | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| FAX | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| HEALTH_PLAN | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| HOSPITAL | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| IP | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| LICENSE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| MRN | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| ORGANIZATION | 0% | 90% | 100% | 100% | 65% | 100% | 100% |
| PATIENT | 67% | 100% | 100% | 97% | 98% | 100% | 100% |
| PERSON | 0% | 67% | 67% | 33% | 67% | 67% | 67% |
| PHONE | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| SSN | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| STREET | 80% | 80% | 85% | 90% | 90% | 95% | 85% |
| URL | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| ZIP | 80% | 85% | 100% | 100% | 100% | 100% | 100% |
