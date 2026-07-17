"""
EC2 Instance Manager
Starts/stops the GPU worker instance on demand to minimize cost.
Called from the lightweight always-on API Lambda/EC2 — NOT from the GPU instance itself.
"""

import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

# EC2 instance states relevant to us
RUNNING_STATES = {"running"}
TRANSITIONAL_STATES = {"pending", "stopping", "shutting-down"}
STOPPED_STATES = {"stopped", "terminated"}


class EC2Manager:
    """Manages start/stop lifecycle of the GPU worker EC2 instance."""

    def __init__(self, instance_id: str, region: str = "us-east-1"):
        import boto3

        self.instance_id = instance_id
        self._ec2 = boto3.client("ec2", region_name=region)

    def get_state(self) -> str:
        """Return the current instance state string."""
        resp = self._ec2.describe_instances(InstanceIds=[self.instance_id])
        reservations = resp.get("Reservations", [])
        if not reservations or not reservations[0]["Instances"]:
            return "unknown"
        return reservations[0]["Instances"][0]["State"]["Name"]

    def get_public_ip(self) -> Optional[str]:
        """Return the instance's current public IP, or None if not running."""
        resp = self._ec2.describe_instances(InstanceIds=[self.instance_id])
        reservations = resp.get("Reservations", [])
        if not reservations or not reservations[0]["Instances"]:
            return None
        instance = reservations[0]["Instances"][0]
        return instance.get("PublicIpAddress")

    def ensure_running(self) -> str:
        """
        Ensure the instance is running. Starts it if stopped.
        If the instance is mid-transition (e.g. 'stopping'), waits for it to
        settle into a stable state before deciding whether to start it.
        Returns the state at the time of the call ('running', 'pending', etc).
        """
        state = self.get_state()

        if state in RUNNING_STATES:
            return state

        if state == "stopping":
            # Caught mid-shutdown (e.g. idle Lambda fired right as a new job arrived).
            # Wait for it to finish stopping, then start it — calling start_instances
            # while still 'stopping' would raise an IncorrectInstanceState error.
            logger.info("Instance %s is stopping — waiting for it to settle", self.instance_id)
            self._wait_for_state(STOPPED_STATES, timeout_s=120, poll_interval_s=3)
            state = self.get_state()

        if state in STOPPED_STATES:
            logger.info("Starting EC2 instance %s (was %s)", self.instance_id, state)
            self._ec2.start_instances(InstanceIds=[self.instance_id])
            return "pending"

        # 'pending' or 'shutting-down' — caller should poll
        return state

    def _wait_for_state(self, target_states: set, timeout_s: int, poll_interval_s: int) -> bool:
        """Block until the instance reaches one of target_states or timeout elapses."""
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.get_state() in target_states:
                return True
            time.sleep(poll_interval_s)
        return False

    def stop(self) -> None:
        """Stop the instance (used by the idle-shutdown Lambda)."""
        logger.info("Stopping EC2 instance %s", self.instance_id)
        self._ec2.stop_instances(InstanceIds=[self.instance_id])

    def wait_until_running(self, timeout_s: int = 180, poll_interval_s: int = 5) -> bool:
        """Block until the instance reaches 'running' state or timeout elapses."""
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            state = self.get_state()
            if state in RUNNING_STATES:
                return True
            if state == "terminated":
                logger.error("Instance %s was terminated — cannot wait for it to run", self.instance_id)
                return False
            time.sleep(poll_interval_s)
        return False
