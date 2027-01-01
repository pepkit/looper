import secrets
from argparse import ArgumentParser, Namespace
from typing import Dict

import fastapi
import pydantic
import uvicorn
from fastapi import FastAPI, HTTPException

from looper.api import stdout_redirects
from looper.cli_pydantic import run_looper
from looper.command_models.arguments import Argument, ArgumentEnum
from looper.command_models.commands import SUPPORTED_COMMANDS

stdout_redirects.enable_proxy()


class Job(pydantic.BaseModel):
    id: str = pydantic.Field(
        default_factory=lambda: secrets.token_urlsafe(4),
        description="The unique identifier of the job",
    )
    status: str = pydantic.Field(
        default="in_progress",
        description="The current status of the job. Can be `in_progress`, `completed`, or `failed`.",
    )
    console_output: str | None = pydantic.Field(
        default=None,
        description="Console output produced by `looper` while performing the requested action",
    )
    error: str | None = pydantic.Field(
        default=None,
        description="Error message if the job failed",
    )


class _Request(pydantic.BaseModel):
    """Base for request models; a misspelled option is an error, not ignored."""

    model_config = pydantic.ConfigDict(extra="forbid")


class _OneCommandRequest(_Request):
    @pydantic.model_validator(mode="after")
    def _check_one_command(self):
        given = [c.name for c in SUPPORTED_COMMANDS if getattr(self, c.name)]
        if len(given) != 1:
            raise ValueError("Give exactly one command, for example 'run'")
        return self


def _request_fields(arguments: list[Argument]) -> dict:
    return {
        arg.name: (
            arg.default[0],
            pydantic.Field(arg.default[1], description=arg.description),
        )
        for arg in arguments
    }


# Requests need their own models. The CLI's TopLevelParser reads its values from
# the command line that started the server, not from the request.
LooperRequest = pydantic.create_model(
    "LooperRequest",
    __base__=_OneCommandRequest,
    **{
        cmd.name: (
            pydantic.create_model(
                f"{cmd.name}_options",
                __base__=_Request,
                **_request_fields(cmd.arguments),
            )
            | None,
            pydantic.Field(None, description=cmd.description),
        )
        for cmd in SUPPORTED_COMMANDS
    },
    **_request_fields(
        [
            ArgumentEnum.SILENT.value,
            ArgumentEnum.VERBOSITY.value,
            ArgumentEnum.LOGDEV.value,
        ]
    ),
)


app = FastAPI()
jobs: Dict[str, Job] = {}


def background_async(request: LooperRequest, job_id: str) -> None:
    argparse_namespace = create_argparse_namespace(request)
    output_stream = stdout_redirects.redirect()

    try:
        run_looper(argparse_namespace)
        jobs[job_id].status = "completed"
    except SystemExit as e:
        # looper exits on many errors; that must not leave the job "in_progress"
        jobs[job_id].status = "failed" if e.code else "completed"
        if e.code:
            jobs[job_id].error = f"looper exited with code {e.code}"
    except Exception as e:
        jobs[job_id].status = "failed"
        jobs[job_id].error = str(e)
    finally:
        # Here, we should call `stdout_redirects.stop_redirect()`, but that fails for reasons discussed
        # in the following issue: https://github.com/python/cpython/issues/80374
        # But this *seems* not to pose any problems.
        jobs[job_id].console_output = output_stream.getvalue()


def create_argparse_namespace(request: LooperRequest) -> Namespace:
    """
    Converts a request into an argparse.Namespace object for run_looper().

    :param LooperRequest request: A validated request, holding one command
    :return argparse.Namespace: An argparse.Namespace object representing
        the parsed command-line arguments.
    """
    command = next(c.name for c in SUPPORTED_COMMANDS if getattr(request, c.name))
    options = getattr(request, command)
    return Namespace(
        **vars(options),
        command=command,
        silent=request.silent,
        verbosity=request.verbosity,
        logdev=request.logdev,
        user_provided=request.model_fields_set | options.model_fields_set,
    )


@app.post(
    "/",
    status_code=202,
    summary="Run Looper",
    description="Start a `looper` command with arguments specified in "
    "the request body in the background and return a job identifier.",
)
async def main_endpoint(
    request: LooperRequest, background_tasks: fastapi.BackgroundTasks
) -> Dict:
    job = Job()
    jobs[job.id] = job
    background_tasks.add_task(background_async, request, job.id)
    return {"job_id": job.id}


@app.get(
    "/status/{job_id}",
    summary="Get job status",
    description="Retrieve the status of a job based on its unique identifier.",
)
async def get_status(job_id: str) -> Job:
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return jobs[job_id]


@app.get(
    "/jobs",
    summary="List all jobs",
    description="Retrieve a list of all submitted jobs with their IDs and statuses.",
)
async def list_jobs() -> Dict:
    return {"jobs": [{"id": job.id, "status": job.status} for job in jobs.values()]}


def main() -> None:
    parser = ArgumentParser("looper-serve", description="Run looper HTTP API server")
    parser.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Host IP address to use. The default accepts connections from this "
        "computer only. Anyone who can connect can run commands as you, because "
        "the server does not ask for a password",
    )
    parser.add_argument(
        "--port", type=int, default=8000, help="Port the server listens on"
    )
    args = parser.parse_args()

    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
