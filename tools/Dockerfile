# Tooling image for the simulator and the test-suite (multi-arch base).
ARG PYTHON_IMAGE
FROM ${PYTHON_IMAGE}

COPY tools/simulator/requirements.txt /req/tools/simulator/requirements.txt
COPY tests/requirements.txt           /req/tests/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check \
      -r /req/tests/requirements.txt \
 && rm -rf /req
