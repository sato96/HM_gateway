#!/bin/bash
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

set -a
source HM_gateway.env
set +a

source venv/bin/activate
python3 -m src.main
