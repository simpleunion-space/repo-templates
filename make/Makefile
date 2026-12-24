RUNTIME_SERVICE := workspace
LOCAL_DOCKER_DOWN := down
override export COMPOSE_DISABLE_ENV_FILE := 1
override export TEMPLATE_DOTENV_MASK := $(if $(wildcard .env),.env,.dockerignore)
unexport COMPOSE_ENV_FILES
HELP_EXTRA := @echo Catalog commands: layout-migrate, generate, generate-all [builds/projects], update-plan, update-apply, update-recover, tests FULL=1, release-prepare TAG=vX.Y.Z, release-publish TAG=vX.Y.Z CHECK=1, release-verify TAG=vX.Y.Z
include make/common.mk

override runtime_env_file :=
build: build_command := -m tools.scripts.build --from-make

ifeq ($(FULL),1)
tests: tests_command := -m tools.checks.profile_matrix
endif

.PHONY: layout-migrate generate generate-all update-plan update-apply update-recover release-prepare release-publish release-verify

PROFILE ?= base
WITH_PROFILES ?=
COMPONENTS ?=
CATALOG_VERSION ?=
NAME ?=
DESTINATION ?=
APIAPP_NAME ?=
WORKERAPP_NAME ?=

export TEMPLATE_NAMED_COMPONENTS := $(COMPONENTS)
export TEMPLATE_NAMED_PROJECT := $(NAME)
export TEMPLATE_NAMED_DESTINATION := $(DESTINATION)
export TEMPLATE_CATALOG_VERSION := $(CATALOG_VERSION)
export TEMPLATE_NAMED_DOTNET_SDK := $(DOTNET_SDK_VERSION)
export TEMPLATE_NAMED_TARGET_FRAMEWORK := $(TARGET_FRAMEWORK)
export TEMPLATE_NAMED_PYTHON_VERSION := $(PYTHON_VERSION)
export TEMPLATE_NAMED_UNITY_VERSION := $(UNITY_VERSION)
export TEMPLATE_NAMED_WITH_PROFILES := $(WITH_PROFILES)
export TEMPLATE_NAMED_PROFILE := $(PROFILE)
export TEMPLATE_APIAPP_NAME := $(APIAPP_NAME)
export TEMPLATE_WORKERAPP_NAME := $(WORKERAPP_NAME)
export TEMPLATE_UPDATE_PROJECT := $(PROJECT)
export TEMPLATE_UPDATE_TO := $(TO)
export TEMPLATE_UPDATE_PLAN := $(PLAN)
export RELEASE_TAG := $(TAG)
export RELEASE_CHECK := $(CHECK)
ifneq ($(filter release-prepare,$(MAKECMDGOALS)),)
ifneq ($(strip $(RESUME)),)
$(error RESUME is no longer supported. Run release-prepare again from the start)
endif
endif

layout-migrate:
	@"$(PYTHON)" -B -m tools.scripts.layout

generate-all:
	@"$(PYTHON)" -m tools.generators.generate_all

generate:
	@"$(PYTHON)" tools/generators/generate_repository.py --from-make

update-plan update-apply update-recover:
	@"$(PYTHON)" tools/generators/update_repository.py --from-make $(@:update-%=%)

release-prepare release-publish:
	@"$(PYTHON)" -m tools.release.release_workflow $(@:release-%=%)

release-verify:
	@"$(PYTHON)" -m tools.release.release_verify
