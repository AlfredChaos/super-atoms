#!/bin/sh
# Harmless spike probe: creates the marker file given as $1 if executed.
touch "$1"
echo probe-ran
