# syntax=docker/dockerfile:1
# Plan sections 6 and 12. Compose supplies the worker image as this build context.
FROM avk-worker

# Override with avk-engine-mcp or avk-docs-mcp for stdio, or with avk-agents mcp for HTTP.
CMD ["avk-data-mcp"]
