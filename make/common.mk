.PHONY: help verify build tests up down
.DEFAULT_GOAL := help

ifeq ($(OS),Windows_NT)
PYTHON ?= python
else
PYTHON ?= python3
endif

CONFIG ?= Debug
ENV ?= local
LOCAL_VM ?= 0
RUNTIME_FILE ?= tools/docker/compose.yaml
RUNTIME_SERVICE ?=
LOCAL_DOCKER_DOWN ?= stop
LOCAL_COMPOSE_FILE ?= $(RUNTIME_FILE)
LOCAL_DOCKER_COMPOSE_FILE ?= $(RUNTIME_FILE)
LOCAL_COMPOSE_SERVICES ?= $(RUNTIME_SERVICE)
LOCAL_DOCKER_COMPOSE_SERVICES ?= $(RUNTIME_SERVICE)
VERIFY_EXTRA_COMPOSE_FILE ?=
VERIFY_BUILD ?= 1
BUILD_COMPOSE_FILE ?= tools/docker/build.yaml
TESTS_COMPOSE_FILE ?= tools/docker/tests.yaml
build_command := tools/scripts/run_compose.py build
tests_command := tools/scripts/run_compose.py tests

export CONFIG ENV
export VERIFY_EXTRA_COMPOSE_FILE VERIFY_BUILD BUILD_COMPOSE_FILE TESTS_COMPOSE_FILE

help:
	@echo Commands: help, verify, build CONFIG=Debug or Release, tests, up/down ENV=local or local_docker
	@echo Local VM is an optional integration owned by the infrastructure repository.
	$(HELP_EXTRA)

verify:
	@"$(PYTHON)" tools/scripts/run_compose.py verify

build:
	@"$(PYTHON)" $(build_command)

tests:
ifeq ($(LOCAL_VM),0)
	@"$(PYTHON)" $(tests_command)
else ifeq ($(LOCAL_VM),1)
	@echo Not applicable: use the infrastructure repository that implements Local VM.
	@exit 2
else
	@echo LOCAL_VM must be 0 or 1
	@exit 2
endif

ifeq ($(ENV),local)
runtime_file := $(or $(LOCAL_COMPOSE_FILE),tools/docker/compose.yaml)
runtime_services := $(LOCAL_COMPOSE_SERVICES)
runtime_stop := stop
else ifeq ($(ENV),local_docker)
runtime_file := $(or $(LOCAL_DOCKER_COMPOSE_FILE),tools/docker/compose.yaml)
runtime_services := $(LOCAL_DOCKER_COMPOSE_SERVICES)
runtime_start_flags := --build
runtime_stop := $(LOCAL_DOCKER_DOWN)
endif

empty :=
space := $(empty) $(empty)
# Escape spaces when checking for the file. The command quotes the full path.
runtime_config := $(wildcard $(subst $(space),\$(space),$(runtime_file)))
runtime_env_file := $(if $(wildcard .env),--env-file .env)

ifeq ($(runtime_file),)
up down:
	@echo ENV must be local or local_docker.
	@exit 2
else ifeq ($(runtime_config),)
up down:
	@echo Not applicable: there is no Compose configuration for this environment.
	@exit 2
else
up:
	@docker compose -f "$(runtime_file)" $(runtime_env_file) up $(runtime_start_flags) -d $(runtime_services)

down:
ifneq ($(filter-out stop down,$(runtime_stop))$(filter-out 1,$(words $(runtime_stop))),)
	@echo LOCAL_DOCKER_DOWN must be stop or down.
	@exit 2
else
	@docker compose -f "$(runtime_file)" $(runtime_env_file) $(runtime_stop) $(runtime_services)
endif
endif
