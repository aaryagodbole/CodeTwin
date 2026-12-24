"""Well-known package names, for the look-alike check of the dependency guard.

A short hand-picked list of names that are widely installed, not a download ranking. It exists to catch a name one
typo away from something everybody uses; a name missing here only means a look-alike of it is not reported.
Python names are in PEP 503 normal form.
"""
from __future__ import annotations

# ruff: noqa: SIM905 - a block of names is easier to read and extend than 150 quoted strings

PYPI_POPULAR = frozenset("""
aiobotocore aiohttp aiosignal alembic anthropic anyio async-timeout attrs awscli backoff bcrypt beautifulsoup4
black boto3 botocore cachetools celery certifi cffi charset-normalizer click colorama coverage cryptography dash
decorator django djangorestframework docker docutils fastapi filelock flake8 flask frozenlist fsspec google-api-core
google-auth google-auth-oauthlib google-cloud-storage googleapis-common-protos grpcio gunicorn h11 httpcore httpx
huggingface-hub idna importlib-metadata ipykernel ipython isort jinja2 jmespath joblib jsonschema jupyter kubernetes
langchain loguru lxml markdown markupsafe marshmallow matplotlib mock multidict mypy networkx nltk notebook numba
numpy oauthlib openai openpyxl orjson packaging pandas paramiko pexpect pillow platformdirs plotly pluggy poetry
protobuf psutil psycopg2 psycopg2-binary pyarrow pyasn1 pycparser pydantic pydantic-core pydantic-settings pygments
pyjwt pylint pymongo pymysql pyspark pytest pytest-asyncio pytest-cov pytest-mock python-dateutil python-dotenv pytz
pyyaml redis regex requests requests-oauthlib rich rsa ruff s3transfer scikit-learn scipy seaborn selenium setuptools
simplejson sniffio spacy sphinx sqlalchemy starlette streamlit structlog sympy tenacity tensorflow tokenizers toml
tomli tomlkit torch torchvision tox tqdm transformers typer typing-extensions tzdata ujson urllib3 uvicorn virtualenv
websockets werkzeug wheel wrapt xlrd yarl zipp
""".split())

NPM_POPULAR = frozenset("""
@angular/core @babel/core @babel/preset-env @types/node ajv async autoprefixer axios babel-loader bcrypt bcryptjs
bluebird body-parser bootstrap chai chalk cheerio classnames colors commander concurrently cookie-parser core-js cors
cross-env css-loader date-fns dayjs debug dotenv ejs esbuild eslint eslint-plugin-react express express-session
fs-extra glob graphql gulp handlebars helmet html-webpack-plugin http-proxy husky immutable inquirer ioredis jest joi
jquery jsonwebtoken left-pad less lint-staged lodash lodash.clonedeep lodash.debounce lodash.merge luxon marked
minimist mkdirp mocha moment mongodb mongoose morgan multer mysql mysql2 next node-fetch nodemon nuxt openai parcel
passport playwright postcss prettier prop-types puppeteer ramda react react-dom react-redux react-router
react-router-dom redis redux request rimraf rollup rxjs sass semver sharp sinon socket.io style-loader
styled-components superagent svelte tailwindcss ts-jest ts-node tslib typescript underscore uuid validator vite vue
webpack webpack-cli winston yargs zod
""".split())
