RUNTIME_SERVICE := workspace
LOCAL_DOCKER_DOWN := down
HELP_EXTRA := @echo Catalog commands: generate, update-plan, update-apply, update-recover, tests FULL=1
include make/common.mk

ifeq ($(FULL),1)
tests: tests_command := -m tools.scripts.profile_matrix
endif

.PHONY: generate update-plan update-apply update-recover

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

generate:
	@"$(PYTHON)" tools/generators/generate_repository.py --from-make

update-plan update-apply update-recover:
	@"$(PYTHON)" tools/generators/update_repository.py --from-make $(@:update-%=%)
