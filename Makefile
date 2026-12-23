export DEVELOPER_DIR ?= /Applications/Xcode.app/Contents/Developer
SIMULATOR ?= iPhone 17

# The data tools need shapely; uv provides it (and pytest) without a virtualenv to manage.
PYTHON := uv run --no-project --with-requirements tools/requirements.txt python
# What reading floor plans takes on top. The plans are private, but the tool and its tests are not.
PLANS_PYTHON := uv run --no-project --with-requirements tools/floor_plans/requirements.txt python

.PHONY: help project osm data data-public plans test test-python test-swift uitest sim device demo readme-media clean

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-14s %s\n", $$1, $$2}'

project: ## Generate WatPath.xcodeproj from project.yml
	xcodegen generate --quiet

osm: ## Re-import everything that comes from OpenStreetMap (needs network)
	python3 tools/osm_import/import_osm.py
	python3 tools/osm_import/import_scene.py

data: ## Compile data/ into build/CampusBundle, with the private floor-plan halls if this computer has them
	$(PYTHON) tools/compiler/compile.py

data-public: ## Compile only what's in git, and update docs/coverage.md
	$(PYTHON) tools/compiler/compile.py --public

plans: ## Trace halls from the floor plans in data/private, if this computer has them (ARGS="--spaces MC" to choose halls)
	$(PLANS_PYTHON) tools/floor_plans/trace_plans.py $(ARGS)

test: test-python test-swift ## Run all tests

test-python: ## Run tool tests
	$(PLANS_PYTHON) -m pytest -q

test-swift: ## Run WatPathKit tests
	swift test --package-path Packages/WatPathKit

uitest: project data ## Run the UI flow tests in the Simulator
	xcodebuild test -project WatPath.xcodeproj -scheme WatPath -derivedDataPath build/DerivedData \
		-destination "platform=iOS Simulator,name=$(SIMULATOR)" -quiet

sim: project data ## Build and launch in the Simulator
	tools/run.sh simulator "$(SIMULATOR)"

device: project data ## Build, install and launch on the connected iPhone
	tools/run.sh device

# What these record goes in git, so it can't show the private halls.
demo: project data-public ## Record the walkthrough in the Simulator and cut docs/media/demo.mp4
	python3 tools/demo/record.py --simulator "$(SIMULATOR)"
	python3 tools/demo/make_video.py --out docs/media/demo.mp4 --gif docs/media/demo.gif

readme-media: project data-public ## Record the feature clips and make the README's images in docs/media/readme
	python3 tools/demo/record.py --simulator "$(SIMULATOR)" --test testFeatures
	python3 tools/demo/make_readme_media.py

clean: ## Remove build outputs
	rm -rf build/DerivedData build/CampusBundle
