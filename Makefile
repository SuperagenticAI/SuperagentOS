# SPDX-License-Identifier: Apache-2.0
.DEFAULT_GOAL := help
.PHONY: help iso seed smoke
help:
	@printf '%s\n' 'make iso              Build on a dedicated native Linux runner as root' \
	  'make seed KEY=…       Make an enrollment ISO from one Ed25519 public key' \
	  'make smoke            Install and reboot in a temporary QEMU VM on Linux'
iso:
	bash build/iso.sh
seed:
	python3 tools/seed.py "$(KEY)"
smoke:
	bash tests/boot.sh
