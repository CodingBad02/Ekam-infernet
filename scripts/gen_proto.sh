#!/usr/bin/env bash
# Regenerate gRPC Python stubs from proto/infernet.proto.
# Run from repo root: ./scripts/gen_proto.sh

set -euo pipefail

PROTO_DIR="proto"
OUT_DIR="src/infernet/transport"

mkdir -p "${OUT_DIR}"

uv run python -m grpc_tools.protoc \
    -I "${PROTO_DIR}" \
    --python_out="${OUT_DIR}" \
    --grpc_python_out="${OUT_DIR}" \
    --pyi_out="${OUT_DIR}" \
    "${PROTO_DIR}/infernet.proto"

# grpcio-tools emits `import infernet_pb2` which breaks under src-layout.
# Rewrite to an absolute package import so imports work from anywhere.
if [[ "$(uname)" == "Darwin" ]]; then
    sed -i '' 's/^import infernet_pb2/from infernet.transport import infernet_pb2/' \
        "${OUT_DIR}/infernet_pb2_grpc.py"
else
    sed -i 's/^import infernet_pb2/from infernet.transport import infernet_pb2/' \
        "${OUT_DIR}/infernet_pb2_grpc.py"
fi

echo "Generated stubs in ${OUT_DIR}/"
