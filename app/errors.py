class MemoryServiceError(Exception):
    status_code = 400
    detail = "memory service error"

    def __init__(self, detail: str | None = None):
        super().__init__(detail or self.detail)
        self.detail = detail or self.detail


class InvalidRequestError(MemoryServiceError):
    status_code = 400
    detail = "invalid request"


class NotFoundError(MemoryServiceError):
    status_code = 404
    detail = "resource not found"


class DraftNotFoundError(NotFoundError):
    detail = "draft not found"


class MemoryNotFoundError(NotFoundError):
    detail = "memory not found"


class ShareNotFoundError(NotFoundError):
    detail = "share not found"


class ShareNotVisibleError(MemoryServiceError):
    status_code = 403
    detail = "share not visible to user"


class UnsupportedShareModeError(InvalidRequestError):
    detail = "unsupported share mode"


class ForbiddenError(MemoryServiceError):
    status_code = 403
    detail = "forbidden"
