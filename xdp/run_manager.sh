#!/bin/bash

IMAGE_NAME="xdp-manager"
CONTAINER_NAME="lb-manager-instance"

echo "--- Preparing Environment ---"
# Clear log files on the host so the manager starts at 0
rm -f ./backend/logs/*.log

# This is the only way to make APP_RECV start at 0
sudo docker restart $(sudo docker ps -aq --filter "label=lb_target=backend")

echo "--- Starting XDP Control Plane ---"
sudo docker build -t "$IMAGE_NAME" ./manager

sudo docker run -it --rm \
  --privileged \
  --net=host \
  --pid=host \
  -v /lib/modules:/lib/modules:ro \
  -v /usr/src:/usr/src:ro \
  -v /sys/kernel/debug:/sys/kernel/debug:rw \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v $(pwd)/backend/logs:/app/backend/logs \
  --name "$CONTAINER_NAME" \
  "$IMAGE_NAME"