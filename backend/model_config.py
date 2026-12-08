import boto3
from strands.models import BedrockModel,CacheConfig
import config
settings = config.settings




def _model() -> BedrockModel:
    session = boto3.Session(
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        region_name=settings.region_name,
    )

    return BedrockModel(
        model_id="global.moonshotai.kimi-k3.1",
        boto_session=session,
        additional_request_fields={"reasoning_effort": "low"},
    )

if __name__ == "__main__":
    from strands import Agent
    agent = Agent(model=_model())
    response = agent("hello")
    print(response)