from typing import Annotated, Literal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Id = Annotated[str, Field(min_length=1, max_length=128)]
Positive = Annotated[float, Field(ge=0)]
Clock = Annotated[int, Field(ge=0, le=9007199254740991)]
Position = tuple[Annotated[float, Field(ge=-180, le=180)], Annotated[float, Field(ge=-90, le=90)]]
State = Literal["ready", "running", "holding", "returning", "completed", "aborted"]
SourceMode = Literal["deterministic", "ros2", "gazebo"]
Action = Literal["start", "hold", "resume", "return_home", "abort"]
Scenario = Literal["nominal", "gnss_degradation", "link_loss", "recovery", "restart", "overflow"]


class Pose(Model):
    position: Position
    agl_m: Positive
    origin_height_m: float
    heading_deg: Annotated[float, Field(ge=0, le=360)]
    battery_pct: Annotated[float, Field(ge=0, le=100)] | None
    uncertainty_m: Positive
    position_source: Literal["gnss", "estimated", "last_known"]
    measurement_time_ms: Clock
    speed_mps: Positive


class Observation(Model):
    title: Annotated[str, Field(min_length=1, max_length=160)]
    description: Annotated[str, Field(min_length=1, max_length=2048)]
    position: Position
    fixture: Literal["crack", "debris", "sensor"] | None = None


class Quality(Model):
    quality: Literal["nominal", "degraded"]
    uncertainty_m: Positive


class Link(Model):
    connected: bool


class Gap(Model):
    start_ms: Clock
    end_ms: Clock
    lost_count: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def check_range(self):
        if self.end_ms < self.start_ms:
            raise ValueError("gap interval is reversed")
        return self


class Diagnostic(Model):
    message: Annotated[str, Field(max_length=1024)]
    buffered: Clock | None = None
    generated: Clock | None = None
    lost: Clock | None = None


class Transition(Model):
    state: State
    reason: str


class CommandEvent(Model):
    command_id: Id
    action: Action | Literal["repeat_capture"]
    status: Literal["requested", "accepted", "applied", "rejected", "expired"]
    reason: str


class Envelope(Model):
    schema_version: Literal[1]
    event_id: Id
    mission_id: Id
    run_id: Id
    asset_id: Id | None = None
    source_id: Id
    source_epoch: Id
    source_sequence: Clock
    sim_time_ms: Clock
    captured_at: AwareDatetime


class PoseEvent(Envelope):
    type: Literal["pose"]
    asset_id: Id
    payload: Pose

    @model_validator(mode="after")
    def time_order(self):
        if self.payload.measurement_time_ms > self.sim_time_ms:
            raise ValueError("measurement time exceeds event time")
        return self


class ObservationEvent(Envelope):
    type: Literal["observation"]
    asset_id: Id
    payload: Observation


class QualityEvent(Envelope):
    type: Literal["sensor_quality"]
    payload: Quality


class LinkEvent(Envelope):
    type: Literal["link_state"]
    payload: Link


class GapEvent(Envelope):
    type: Literal["gap"]
    payload: Gap


class DiagnosticEvent(Envelope):
    type: Literal["diagnostic"]
    payload: Diagnostic


class TransitionEvent(Envelope):
    type: Literal["mission_transition"]
    payload: Transition


class CommandLifecycleEvent(Envelope):
    type: Literal["command_lifecycle"]
    payload: CommandEvent


EdgeEvent = Annotated[
    PoseEvent | ObservationEvent | QualityEvent | LinkEvent | GapEvent | DiagnosticEvent,
    Field(discriminator="type"),
]
CanonicalInput = Annotated[
    PoseEvent
    | ObservationEvent
    | QualityEvent
    | LinkEvent
    | GapEvent
    | DiagnosticEvent
    | TransitionEvent
    | CommandLifecycleEvent,
    Field(discriminator="type"),
]
event_adapter = TypeAdapter(CanonicalInput)


class Batch(Model):
    events: Annotated[list[EdgeEvent], Field(min_length=1, max_length=256)]


class CommandRequest(Model):
    actor: Id = "operator"
    session_epoch: Clock = 0
    action: Action
    expected_version: Clock
    idempotency_key: Id
    expires_at: AwareDatetime
    mode: Literal["live"]


class Plan(Model):
    route: Annotated[list[Position], Field(min_length=2, max_length=128)]
    expected_revision: Annotated[int, Field(gt=0)]
    scenario: Scenario = "nominal"


class NewRun(Model):
    expected_revision: Annotated[int, Field(gt=0)] | None = None
    source_mode: SourceMode = "deterministic"


class NewMission(Model):
    site_id: Id = "riverside-bridge"
    terrain_version: Id = "riverside-v1"
    name: Annotated[str, Field(min_length=1, max_length=100)]
    route: Annotated[list[Position], Field(min_length=2, max_length=128)] | None = None
    scenario: Scenario = "nominal"


class Flags(Model):
    gnss_degraded: bool | None = None
    link_down: bool | None = None


class Version(Model):
    applied_sim_time_ms: Clock | None = None
    expected_version: Clock


class Review(Model):
    status: Literal["open", "reviewed"]


class Login(Model):
    role: Literal["operator", "viewer"] = "operator"


class SessionMode(Model):
    mode: Literal["live", "replay"]


class ControlPoll(Model):
    local_control_version: Clock | None = None


class Receipt(Model):
    applied_sim_time_ms: Clock | None = None
    command_id: Id
    control_version: Clock

    capture_id: Id | None = None
    captured_at: AwareDatetime | None = None
    status: Literal["applied", "rejected", "expired"] = "applied"
    reason: Annotated[str, Field(min_length=1, max_length=256)] | None = None


class DecisionChoice(Model):
    choice: Literal["repeat", "defer", "close"]
    version: Clock
    actor: Id
    rationale: Annotated[str, Field(min_length=1, max_length=500)]
    expected_version: Clock
    session_epoch: Clock
    expires_at: AwareDatetime
    idempotency_key: Id


class RepeatRequest(CommandRequest):
    action: Literal["repeat_capture"] = "repeat_capture"
    finding_id: Id
