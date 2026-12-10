# Load Testing (T-062)

Install Locust when running load benchmarks (not required for unit tests):

```bash
pip install locust
locust -f tests/load/locustfile.py --host http://localhost:8000
```

For headless 1,000-user spike tests against a full server stack:

```bash
locust -f tests/load/locustfile.py --host http://localhost:8000 \
  --headless -u 1000 -r 50 -t 2m --csv=data/reports/load_test
```
