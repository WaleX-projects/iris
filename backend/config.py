from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    
    aws_access_key_id: str
    aws_secret_access_key: str
    region_name: str
   


    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        env_file_encoding="utf-8",
    )


settings = Settings()