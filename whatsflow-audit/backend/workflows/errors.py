"""
Domain exceptions and error classification helpers for WhatsFlow Audit.
[Part: Transient vs Permanent Error Classification]
"""

# Import httpx so network timeouts, connection failures, and HTTP status codes can be classified accurately.
import httpx

# Import our ErrorClassification enum to return canonical DB-storable classification values.
from .models import ErrorClassification


class WorkflowStepError(Exception):
    """
    Base exception raised when any step in a WorkflowRun fails.
    [Part: Workflow Step Execution Engine]
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "WORKFLOW_STEP_ERROR",
        classification: str = ErrorClassification.PERMANENT,
        response_payload: dict | None = None,
    ):
        """Initialize structured step error metadata for DB persistence and alerting."""
        # Pass the human-readable failure message to Python's base Exception constructor.
        super().__init__(message)
        # Store the machine-readable error code (e.g., PMS_TIMEOUT, HTTP_504, META_131026).
        self.code = code
        # Store the classification (transient vs permanent) controlling retry behavior.
        self.classification = classification
        # Store optional response/exception JSON details for the React Error Inspector modal.
        self.response_payload = response_payload or {}


class TransientStepError(WorkflowStepError):
    """
    Represents temporary external failures (timeouts, 5xx, 429) eligible for Celery backoff retry.
    [Part: Transient Error Auto-Retry]
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "TRANSIENT_ERROR",
        response_payload: dict | None = None,
    ):
        """Force classification to TRANSIENT so the Celery worker schedules backoff retries."""
        # Delegate initialization to WorkflowStepError with ErrorClassification.TRANSIENT.
        super().__init__(
            message,
            code=code,
            classification=ErrorClassification.TRANSIENT,
            response_payload=response_payload,
        )


class PermanentStepError(WorkflowStepError):
    """
    Represents non-recoverable failures (4xx, bad config, Meta rejection) requiring immediate alerting.
    [Part: Permanent Failure Detection & Alerting]
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "PERMANENT_ERROR",
        response_payload: dict | None = None,
    ):
        """Force classification to PERMANENT so retries are skipped and operators are alerted."""
        # Delegate initialization to WorkflowStepError with ErrorClassification.PERMANENT.
        super().__init__(
            message,
            code=code,
            classification=ErrorClassification.PERMANENT,
            response_payload=response_payload,
        )


def classify_http_status(status_code: int) -> str:
    """
    Classify an external HTTP status code as transient (retriable) or permanent (non-retriable).
    [Part: Transient vs Permanent Error Classification]
    """
    # Treat HTTP 408 Request Timeout, 429 Rate Limit, and all 5xx server errors as transient.
    if status_code in (408, 429) or 500 <= status_code <= 599:
        # Return TRANSIENT so Celery retries automatically with exponential backoff.
        return ErrorClassification.TRANSIENT
    # Treat client errors (400, 401, 403, 404, 422) as permanent configuration/data errors.
    return ErrorClassification.PERMANENT


def build_error_from_httpx_exc(exc: Exception) -> WorkflowStepError:
    """
    Convert an httpx exception into a TransientStepError or PermanentStepError.
    [Part: External HTTP Resilience]
    """
    # Network timeouts and temporary socket connection issues are classic transient errors.
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError)):
        # Wrap the network failure as TransientStepError so the step can recover on retry.
        return TransientStepError(
            f"External API network timeout/error: {exc}",
            code="HTTP_NETWORK_TIMEOUT",
            response_payload={"exception_type": type(exc).__name__, "detail": str(exc)},
        )
    # HTTPStatusError carries a concrete HTTP response status code from PMS or Meta API.
    if isinstance(exc, httpx.HTTPStatusError):
        # Extract the numeric HTTP status code from the failed response.
        status_code = exc.response.status_code
        # Classify whether this status code merits automatic Celery retries.
        classification = classify_http_status(status_code)
        # Safely capture a snippet of the response body for operator debugging.
        body_text = exc.response.text[:1000]
        # Build structured payload stored in WorkflowStepExecution.response_payload.
        payload = {"http_status": status_code, "body": body_text}
        # Instantiate TransientStepError when 429/5xx/408 occurred.
        if classification == ErrorClassification.TRANSIENT:
            return TransientStepError(
                f"External API returned transient HTTP {status_code}",
                code=f"HTTP_{status_code}",
                response_payload=payload,
            )
        # Instantiate PermanentStepError for 4xx client/validation rejections.
        return PermanentStepError(
            f"External API rejected request with HTTP {status_code}",
            code=f"HTTP_{status_code}",
            response_payload=payload,
        )
    # Treat any unexpected non-HTTP exception conservatively as permanent and surface it clearly.
    return PermanentStepError(
        f"Unexpected client error: {exc}",
        code="UNEXPECTED_HTTP_ERROR",
        response_payload={"exception_type": type(exc).__name__, "detail": str(exc)},
    )
