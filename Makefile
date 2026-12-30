PYTHON ?= python3
RUN := $(PYTHON) -B

.PHONY: test tour app qa check-ui check-bundle evidence
test:
	$(RUN) -m unittest discover -v

tour:
	$(RUN) scripts/tour.py

app: tour
	$(RUN) mac/build.py

qa:
	$(RUN) mac/build.py --qa

check-ui: tour
	node tests/flow.mjs

check-bundle: app
	node tests/flow.mjs --bundle

evidence:
	$(RUN) research/oracle.py
	$(RUN) research/order_oracle.py
	$(RUN) research/matching_oracle.py
	$(RUN) research/one_answer.py
	$(RUN) research/quote_oracle.py
	$(RUN) research/transport_oracle.py
	$(RUN) research/inverse_oracle.py
	$(RUN) research/recourse_oracle.py
	$(RUN) research/benchmark.py
	$(RUN) research/power_loss.py
