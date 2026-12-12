DEMO_PROJECT ?= terraintwin
COMPOSE = docker compose -p $(DEMO_PROJECT) -f compose.yaml
PROFILES = $(COMPOSE) -f integrations/compose.yaml
UI = npm --prefix apps/operator-ui
.PHONY: demo demo-reset down verify benchmark storybook ros-demo gazebo-demo ros-finish gazebo-finish
demo:
	$(COMPOSE) up --build --wait --wait-timeout 240
	python3 scripts/ready.py "$$($(COMPOSE) port web 80)"
demo-reset:
	$(PROFILES) --profile ros --profile gazebo down -v
	$(MAKE) demo
down:
	$(PROFILES) --profile ros --profile gazebo down
verify:
	bash scripts/verify.sh
benchmark:
	cd apps/operator-ui && node tests/benchmark.mjs
storybook:
	$(UI) run storybook
ros-demo: demo
	python3 integrations/capture.py ros2 start
	$(PROFILES) --profile ros up -d ros-recording
	python3 integrations/capture.py ros2 wait
gazebo-demo: demo
	python3 integrations/capture.py gazebo start
	$(PROFILES) --profile gazebo up --build -d gazebo-recording
	python3 integrations/capture.py gazebo wait
ros-finish:
	python3 integrations/capture.py ros2 finish
	$(PROFILES) --profile ros stop ros-recording
gazebo-finish:
	python3 integrations/capture.py gazebo finish
	$(PROFILES) --profile gazebo stop gazebo-recording
