# Configuration reference

The method reads its templates from [the implementation directory](../code/Method/ChangeWiki/llm/prompt/). Files under this directory are matching reference copies. Editing a copy here does not change the running code.

- [requirements.txt](requirements.txt) preserves the original UTF-16 dependency snapshot. Use an isolated environment. Some optional analysis scripts also import Graphviz, igraph and NLTK. Check the imports used by your analysis.
- [Model configuration](llm/demo/aliyun/config.py) reads `DASHSCOPE_API_KEY` from the environment. Supply your own credentials locally. Do not commit API keys or .env files.
- [Code-level prompts](llm/prompt/) cover files, classes and functions. The optional Commit branch refers to a separate commit_prompt.txt that was absent from the deposit.
- [Architecture prompts](arch/extract_features/results/) and [alignment settings](arch/arch_changes/settings.py) support module-level analysis.
- [The project runner](run_5_projects_parallel.py) is a snapshot. Use the version next to the method code when resolving imports and adapt example paths to your own workspace.
