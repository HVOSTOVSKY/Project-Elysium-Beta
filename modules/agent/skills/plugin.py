"""Manage the Markdown instructions Eliza writes for herself."""

from __future__ import annotations

import logging
import time
from pathlib import Path

from ely.core import quiet
from ely.core.morph import overlap
from ely.core.scope import current_role, current_session
from ely.i18n import RUSSIAN_SKILLS, pack, profile_locale
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool
from ely.kernel.bus import HookReceipt

from .assessment import Assessments
from .library import (
    LINE_BUDGET,
    NAME_RX,
    STAGES,
    TOKENS_ADVICE,
    Library,
    Skill,
    contract_of,
    parse,
    sync_bundled,
)
from .lint import ERROR, lint, report
from .semantic import ProcedureRAG
from .suggest import (
    best_match,
    build_hint,
    enough_text,
    format_tool_hint,
    human_words,
    tool_skill_candidates,
)

_log = logging.getLogger("ely.skills.plugin")

PREVIOUS_GUIDES = {
    "python-craft": {"6b570cf06bcc1c0ffbdcd4bd98d5a5e13c0b0d7d5331eeacf3b292184b149a3e", "1d4b4dadd75990558b1452af4d3b3bf1cd16e3d9053b4b1376c8226ae1d350eb", "de077ac98ffb9aca9db7a199f645675c90c0ebcf7e09c7153d784a084bcd55a8", "14405e8153f8142194c0db144bb18d27dedddffc60a38a48f5b777e1c6216e5a"},
    "presentation-design": {"15f23523f1f330cdbec16a11405852a98bf1962b8c55c9c7cfe3d0824927df86", "dd699192dd05a17b5ae861f5e15cc6c8ee775a0cd20d7f49b02ab8c078bb8cbc", "08361d469c452ef0b3ce8423b835b4549ef10140f67c633ed72de079a60f13ed"},
    "llama-tuning": {"6c9b8d22e09a357c8eb647361f9443786d6f13acc803b579d52ed15bcd91a429", "11957a7f63b99664e045348751932828b4252ab18003e9e62f31423d2228481c", "f8ff96ee09c39895699b2631741ad3bbcfd03d50e272effed3a78fba7f17edf4"},
    "design-direction": {"9df4b4d059a1970a1749af70f0dc2cdc37bb6c1509d193e78b3fd311203dfe27", "ebe2f61b53675f61f081d9469518afbe66a09936971f62dfa49f6b19de4d4460", "2e5337ce2a32aa5cc2d5fd8ec27a99e96a1fce1cf0ba478de1e61724bac21658"},
    "app-scaffold": {"3c7fcb05220e6845b1869352a822c351f2ae1ceb9f35c00180d8249b36c08188", "d9cc93fcb35be2167b45e179f2880cec925086ba93bb65ec21b9cbc2acc7e9fe", "52a7059e262baad818a948bf7393959fd0f66c037c5513adb33fc31072114912", "72589cdc0645c695f1725a4ee93922f26ed22d4fa74bf959b50fa419aaf2d8a2", "c6a8ea655bc467d6cfccd9e26b88b62abdac257fbb6a7bab7445d41c74f9cd62", "5f3cdb70a7afba80732c1bddaf75bf5f1d49613dacf91a64a6573a30e336a6a5"},
    "code-ladder": {"711ca0cde531eda5dc56a7690036447c853bf3f8a8826de36eab94477e0b9ce3", "648a7895bc6396f4c8970a62f98e82139f7d45db43ca3d7836ce55de72cf2db4", "fae8c1b727d82afd0ee8c3ef061d2f7f3e8c725f7a313f62333f247f2858bed4", "080e81005f0a74d80281876b92d65500c4ee7e0f9989ce2ff1f1c74290db438e", "d3196f31db4d3dad5e546fa42af42c552b77a51a4938d39cf657a09302a82c7c"},
    "code-reading": {"619a4d55154843c99d7c2eb37cea26c188c47f0d3080e4cb8e5518bdc3f0dd10", "9821e1ec5880b799208726efb81d96a71bd3f7a9ae5310774e15b14a1f0b2116", "ff55c75c6c71747071a73c30e73f6c9cab295a7e9cb4d7401c0750c258f082da", "c5d0deac29bc52d8d6bb6ab641ac4bb702ce566748debed5951a948c7acc1581"},
    "code-review": {"bc2fc3d3d8f982d2ff9b5146f8a6f921a04a15e1827c6ff39628f3e0e81e861d", "092c57f522b61e678ca354fdb088e65f9964f03dbd5583cb6029c08ba293bf77", "933e3c8b75dfedb7aee4309e563a8851a9f63a02a92135fce9d48df5991493b8"},
    "daily-planning": {"b4ac71e381a642a81a5fb7c66414e2812f75f5add442d3f26a6aebe5a3e79306", "6b9ab42ea2e497037901e558231ab52db46e7273889924755d20c26c3dc8c767", "1830284cdc629102a01062d3c79cc5a961cfb813f8b0d4d18ba4ccc79436685a", "390faa63acbf6f1412bf231b4a481b88c24b843fa2bc7db3d4c5f78e175353b7"},
    "data-analysis": {"c6ca9c949b8a1c7e31411e2392b23769cec7ed42398ed88fd4d72b5e74e80c47", "de19bc840c20a1044bbb5948db8a6043c93376f464f5f8878697b0577bff1dd0", "f4c1569571c05c5affb6f11ae7012a4217f4965bf230059d67904e76e4f3354f"},
    "debugging": {"7929bca777b60c4c280d4fa1cef6da7b87087a815889c57e896b26f0dd1a5cdf", "c8b358d0049f9552e095b53537e003a8ee241103c5ea282d607de64f165ecba9", "bd5b50c54cf325d14530abdd2d931a79e14734e0cc704ff598e0f10bb020fd98", "59742fa1c5f68bae89dc0e06f06ee34a7bebf3e5dc9d5310b64a45049b6e686a", "7d6a8b71dc7442d08dc3e4272c14ade693ba4bf46ddba781c7b9de6952032c8a"},
    "draw-settings": {"19e1787749f60715795c912d63cc5b03389d99bd1df4981b239781e26390f258", "4bf8fcd03bfbd34647c22781fb504579a62f187216b2c8e1470b709fec44a85b", "09c4fc98ae98f27f3fbf757b3740ca84b3fb943c51d4c23b328c10c1223ebb5e"},
    "elysium-craft": {"6aece8ce07a5820c3b7584d6791799c59cc205e973dd17a8b0572285c807506b", "1fc02ac64a33595c9a1b48f417a341caa1c5d4d58e5a57bf01bb7415301f9c1b", "02a9011327a03c6371627ae7148aa70c7fe66fc753ba810181a8a8c8d9e088c6", "87c2e83612b9766e723e2257007291c3cc7e622fabb9aa8067f712fe8f5cf344", "5a69de8e74bcb26490631fc1dc8c492567e1fdf98ef0d6f9a3de463f91b22416"},
    "explaining": {"59c8d3677eb8db3d6cb483512e071c82abd6ea9e98e405b576a03e6c414f83d2", "cce2af646822e757e6a515c055a9d95d7821e4024dfa3ab6857deb2630a65b1f", "c248e5bc2f4ee8dc7610358d03312f2f80921d8b371d78d8b8bde5c28129d202"},
    "gamesmith-guide": {"82b52d427a6bffd2af144ec09bf12c8ab9b86147131960aaa7e44ad7ca0109a4", "caa626ffbb75a0dcf44febf561970d76397b73f8ef997c51fc1ece44a80e72ce", "bc76f2ad83316abff2fe066c930df72030c38079278f1e04e25cb19def64c232"},
    "git-workflow": {"57bd47cf66682eda950b644db49c7dcb44f59aa0318a3ee87438141c72c4117c", "d4ae5f059e0609b73307dbb0a1f06de8c9d5a822218ac466b1c4c8fcce8cefd2", "366ea8c68ccafeff41a751a9eee4781cb6980adb6430e96ed56559d3aac5280b", "6be6bbbf26a82d2981a161ab744a8d2c11e1efdccd025890e33022e63ef5ede4"},
    "gm-system-dev": {"bb0c33127fd1995388665ca6a08395d70bafb4c49328f3ed05b35f5ef9799792", "8ee6e58607c4298c4243b7da67f015409110ced58f18189e063bf5b08f6c0cd7", "e14e9621f2db505e842a275f9a61d9d80083338846203c5be4aeb4a4b752d240", "8a781441730a10ac0e02278e4e9ebb5c1a2692942ac74072619861349cbb0b29", "0df06e23466ce94951e1f8fc6035ba48b2733a818ab67660013abecd6aa933a0"},
    "http-integration": {"1fd6c56d921f76d1f14f37130cace5c64250f34c0f5845d7583219fb614c81a2", "f688ca8dc28d547014c03a9346f7b5b0afe86f502339c3c0b82dc6a27d65d12b", "f0c8516db0aac81e38b662d66c42a2de3488d08e9ddea656d51fed48ba2acf43", "faf5c1a00776f3f953165959bb16bbf8b9d69a01f4004712003ab48c61e7a1c7"},
    "image-prompting": {
        "fe54c4c9e19fb50c9a8eb094c6ad4ba564e64ddd1b54721b2f3dff980a177ee5",
        "797e567e673c05b5ea437ad25b42cf9a1dadc3514d9daa86b5330092274cb661",
        "b0c6b80b85f4f1dbde45439f459b4151b80df9b5dbf7e64b749ddea6d5c4c152", "90c9815f63fb13b3dfd0f071e2a8eca19006f28dfe3316eff4f27b49961d2177", "8e5688c8d3b903eb5a27619f3efa1da1015bd330819d11d5ab61505176c0a892", "bb35d0d9c16988aa823f122c4006a25776f79952de0bc3b8cbf142697f9eb3d2", "b3bd4101b7c59aa029d3917037527c97a474d5c90616175b01877ff631aadfc2", "2c561112ab2003e6ef3eb4ecf578d55b2df61806b9210f693d852fa5404c92b9"},
    "long-task": {"c4707fdf0c6afed252d1dcd56b42e238354cad4bcda8eeae690d6b832881d19f", "f755c95353f612f613167fad92bd03969cfa9206beef11b58a860c788326f3a5", "7754c84a57c90cc2199a884f6edf21c40f2100f50e13bb8970e16bef701c3bef"},
    "longform": {"2ba53f226177575613f8a378c1075c0308aa88306b25a5007c080aacf5889ded", "4b410b967faf94bbba782de530708aaa197d1a1e895d6b84989f86c1eab95e63", "1543bbc66093b67043f88088d388cb51183a643df15f93da4fe4d73285728e98"},
    "memory-hygiene": {"cce95c80a6ac48c4621c17ffdd4bfb7bc318d76555c92543653d68ec8549d190", "019b6fa4e2adae43ddeea7680b43a1069e61b174f13250eb2aa8cda6b1cac57e", "ad1d2f1f3abcd19aa5a535886bea0dce546a2c09cdd3e3cf0d6c802861a1746b", "09ef8ed0530cec8937af7fc7211620dd8341177e4e50e225a8a6dacd8cf3637e"},
    "music-composer": {"b8b096706a9742eb7652a67026c52cf6e054b52f30eb71fa216bbefe4d375dec", "d32a8d2021b7c195327b8c9292ac9ff1b11a95ba8f3a912693001b73b00fcf5c", "c06c6c514c5fceb981abe76821450feda4f7d5477e14f7ecf3c822e5a12c2f60", "a77a809abb7f10d659964c13a0e2423e4d6126e88c829e007922e6b14de146e2", "fba72e0ba68b440fac361775e4aee09b78b049ee1857424e9680560708933314", "209a9541b368b5cce161a1b5f16a96882fbbafd5ad535c2948d5842c133dc318"},
    "nightly-tests": {"5693107e888809555341bde4d9c1460d2ca0df7c25d1355ff902a588d9df1724", "a6bb42843940d5362f50a5ad016a4bc214f24248ee0848a8163da408c309ebaf", "1cc886cf128020a0ba0622f6e5a5c3a88ed0feb1a1c0451208d1f75f0b6d1fa4", "b38e8bf55c152373c45aa669e54ed6e22c14e4f79621b59f76599b2d0790842b"},
    "performance": {"de2e338824f4cf866f06a9def18f86478f2749bea1aa4cf6ca55baa00545171a", "bc8a95d3352a64579ac0d411c6a3136a1ed71be12adee73224b6da9be546d801", "bc89749a6e7baed80a64008ee636153cccbfbb312049f99388374b8885ca3466", "11955a55e373b2eed86609f5eedf80d3d1428e0bcdafb04e2c0c2c9cb0347500", "d3332939767ba7626322a3ec7e6e508298f154bb1a0ad39123203d12d5ec5a50"},
    "project-workflow": {"59ccd088e9df42232d1effcc05e948f5baac781bbbefdcb2e8c2e15a02a1d860", "92b14863c5bfbbc3023e0d6d9a12cabd8be6d2902483b327489e07224c03e231", "507791b09bd0173fce4445c1c0a61cf9cab8742b71c93253d9dda90e834b9dae", "03f6d5f6775cec2307b43a1dbb4f82287d46a91659ba9327ea6a6ab65a892575", "16fef97f978617467cc9b0ba2bf8e1f15446e9d55a004aabefb367ba40cd9652"},
    "refactoring": {"f01248bc03e140bdb24d48d7004e103c378328314eeaf7289fc79bfa1e4956f8", "df9cad44b4c3c61186f63c69f268a4ae24f4b85f49f55c2fd24abedbf5cc4a12", "fae52c7f7b3995181e6bf40a5a1efe5c6d5edab24cefe0b594a64d671a6901a9"},
    "security-review": {"3a748aaf6d61d8451316e8b3a4d7671c245f7b01316c4932750bef0fec66c93b", "8b49babd20b88d022e360493124bb9e566de4930a532d82be8c3be51f572d444", "d86042b16bbcb787aff63c884bb1380e129eac28f26437f0f42d7689d6a95b1f", "b3c52fd00c8b9f5880732d652868b9510deb446925e240aad0cd89958e5f5543", "2376274e6712088e859fb6d68d4b8fa10e03be103f98e6cac2718b13dfb1d80d"},
    "self-diagnosis": {"c29df286557fa9ddcb099b84b94643a17ac792bc8519b304942d28fb2abe0eaa", "be2775fe3fe0ead853eb32fb6e614c36fc9c7aadd818258e9025879e082465ac", "472eb96c66055e5117567e91f2f5f8205e3c4771087723f84a7e56dbb16d49d0", "9547e8b2fab65598f6c62ba53fc3d098993010a20aed315aa4e30d50c966cf02"},
    "self-improve": {"82499e7c137f0715d8dda9f28656f4c7c6a2d0610c55c2e944f501d22faaef15", "523a56e57bc5fc2a722bd12075b14c8fe2b514cfb7c5963856e271617cbeebdb", "8a7527dae166f7864924d2fcad5c15859340221c38d903378b8fff551048dc15", "05738eadd3e75cd6b9a891e5a751ea7c57af7d0cd7719e377c53dbda962d5540", "6eddbd195fa54332d2b060c3d7b11765ba1d9a172f2ca3953385d35166f47680"},
    "shell-linux": {"5c23a3b41f10a82ce9606137c2e0afd59b26a2f10f6caa5462f978d4c240231f", "7525e4a36edccb583e4b76e8261fdafda06b34cfae82486e986fbd4969d03292", "bcf097f63a0889bf9021d03d55b90e0c0d58572dc6b42ed4d7168a9e3dcb470a", "4020301e694b1a90b2ef07519dd790c6314881e5a8c8112cba4c7965fede7b6a", "27cea642bae0478cb2fe8e62f3c20f81165f8accdc53fff7d16aa481098d2dca"},
    "skill-assessment": {"94d95b5c5b006a0d870ccd0d3a1a7dab17c5bf44b4c63b5b49143a766003eaa8", "4ed19af721167becd5ab7986468df6132ceadcb1b4c536d8352763b5e0590fd4", "eff0c0832f3ae4d77d60f903ebe4aeba827240c20adad2ff5912d2e9d9771ae1"},
    "skill-authoring": {"8b17da784af645d02d32c62ecbea0788786ed6ac59e9d3c391a641d4c7017879", "5b93dd24b9583328620ba503d5a714fc2e41a6d485c2f4989a74507d680af01f", "4fa3f3a09c1a90b2ea94895c5dbe8ea28c62466787bc1490cdc02da00b595f1b", "03ba6272077b089a1c61c8c77e0d115988f56265ca1b6b90e752ea8842e6005a", "4167407fda915dda7328ff8af645829f2fdde21364c81ba9dd9e5914eedf4054", "00c4ea3287559bf9ede99e183a6e4cc40f5d247b2104115e39b40b726d7bf977"},
    "sqlite-craft": {"6b09207891b6a8eb1eb1ad1609ea6b8ada71e6b29d21b754cbca89cf8659659f", "21e76f57ef1bb2f6e50f37df7b321b8ebbf709199728c661f8953f4c27040cdb", "a0a3d52eea3ca82ba00485d3e138b0bb24b1f61cbcb5bd49c20f244d10de629a", "5b85d69b8a5e98a8a912553af1a367923d2b98f51b433dad7ce5fa3517f36535"},
    "storytelling": {"8610e55b432aed18a0a8a82018fcea3c766d053ff7e2492ca31db35bd8ea61c8", "681df0dcb2430a473c7465ea6cedbcf0ab93d2ba431759c157a62cf2a3a82310", "c20a7ba6c06eb921cd7cc78e4d78884d89f7689c37223cd3adcb09063cb9075f", "2e564d858390f4bc4e51c6b47cb8b8b144daa295cf157537e0ba815b57235c5e", "20499fd5b640fa48cb3df8ce2b212a65ae18e9fc843f5e9d2fd5fbe3976013c2"},
    "studio-workflow": {"774d0b5b3b8a39ee689e70c9fa9ce06b56c1f32be9ac9e13ee8b42c9c13cab59", "5a987a40a8a7d772651589c737bcf4478544abf8519bd9dff8250fe4703fced7", "39af2ce7e4061d48f38f4be09155d4cfaf6bd4d64e9cad2935888277baf242e5"},
    "telegram-ux": {"b4873912ab143fe5bc3b78c58e39028515076dd3ddc52addf36e0851920af63e", "1a6f79f6d27b8e330e06aa3c585988399450ea6cc06f8f1051b2653c953ac8d8", "a1bda447a36face9e242dd732e42c650aad6be9942e6a95049479fb8ba4dc447"},
    "testing": {"d1bce568073ac3ec205bb64512cf2f2c404dfc17b6ed5d50df467669ab8c8922", "ce17d3bbf26bb3518d68411bc73a74d8597493b3a2e66fb5fa21e9d047239f7a", "c56334ad7f8900ce455f307ada3dfcaaf98db93977781dca8db76a769ef16e11", "1492d7d086745107ac9a485f8dbe56d9bbee691fe41f3f02290956b3bdcd8617"},
    "ui-ux-design": {"8b8de5866815a743455513c0dfe4451bbb7aa0436f77739843066a4ced8c303d", "c822fa5cef1511fb943914df1e7614fd6a2a878b2638769748a9ec8b1ab34283", "68670e28e812c87341562190d4114b1b2e06d5e04b1538453e22a612ecc669af", "19a6353808f30a0e7f7473c6ca9af8e5fdac6fdf1551876323acc1ffba87b053", "ed2e76a20f1a8537e590773211c9c30ba9b31b525587b803b6d00c87811ca808"},
    "voice-workflow": {"762a1c4e660eecdd0a2ec55146ddfcb5f58960f5c7d3c44de47b9b2c0856fbb3", "238632b960beb5a9234836f6e4c2a667c1799603718a526189e51dbe8564cf45", "dbb15bc8a77e3b960738f9d1872c73e44669f05d28ce0851beb5b9ec08f5c41d"},
    "web-frontend": {"5fb7793f1b86297d4e34df5f16a98705041dbe6e1682db533326a863c2ff82c9", "1647a45c260e9ad0e81ddc4f57f759ac63686e6de5254047adaf2f6d964bc93a", "c15f2ef823aa594bc0d5c2906f9c819a25a5321eb95202781fc9fa23f9fd6744"},
    "web-research": {"c700789f739018982fbf5e735340dbe5ced9056e0ec55bce4b41b577f53b072b", "ed039d3ed0f44e2419bef2233e67271193848d1645b9e6d440c2c4fe559f051e", "0e228b3cae031d88d9115e2d9dc65b86c306e3988d0095e1fb02a01b0efe078c", "38bc21cd7a44b522888f273f72d90f8c62bfaaf37c9f0e7debd5dcef55564886"},
    "gm-campaign": {
        "694389c1256c2e4a17aa216cf60f927f37d1734a5a7cc2fe665fe816d389f9d0",
        "5952cdc34d2b50ff77a47679fa1de2926dbdc748743dbcdde067cd44c5f5807a",
        "87514b63ab244a5882b51cc4b02f88dade3e3e3f2eccfbb677803bc5aa121780",
        "672e87793ff2bd6712e98abc331aa3dee93b8754cbfff672396c824ed52748a3",
        "b602681b7075080e1070da9708eea0d43d44a824da1c9f31fc258ade9c3ceb87",
        "bd54d3348b262075b2fc8fa37bf4fe50b961da2a627e0521b3fde86f859acb81",
        "55c3b5ef2e31bc767806f339686b4613031fb2a0ef49e08ec17db99888c2a726",
        "0dbe705dae9a9bfa2b8e6fbc883a5f9d229bf852ed73f7a25dcadb074dd3f0dc",
        "63ccefec8e5fbb5d85db372e55d33d6433ac8b7ed218fabb9f66f658ff6b5195",
        "7fbfd9f364a00fb8a03e9189acb489bdfa468b56c5e1b9219ed8a1a40ccc3fad",
    },
}

__all__ = ["INDEX_BUDGET", "LINE_BUDGET", "LOADED_TTL", "NAME_RX", "STAGES",
           "TOKENS_ADVICE", "Skill", "SkillsPlugin", "contract_of", "parse"]

LOADED_TTL = 1800.0

INDEX_BUDGET = 3600

LONG_WORK_CALLS = 15

NUDGE_EVERY = 24 * 3600.0

FEEDBACK_SCHEMA = """
CREATE TABLE IF NOT EXISTS skill_feedback (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    helped INTEGER NOT NULL,
    note TEXT DEFAULT '',
    scope TEXT DEFAULT '',
    ts REAL
);
CREATE INDEX IF NOT EXISTS idx_skill_feedback ON skill_feedback(name, ts);
"""

class SkillsPlugin(ProcedureRAG, Plugin):
    manifest = Manifest(name="skills", version="0.3.0",
                        provides=["tool:skill_load", "tool:skill_write"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.store = ctx.store
        self.root: Path = ctx.cfg.paths.skills
        source = Path(__file__).resolve()
        assets = source.with_name("bundled")
        if source.parent.parent.name == "agent" and source.parents[2].name == "modules":
            assets = source.parents[3] / "bundled_skills"
        self.bundled = assets
        if self.root.resolve() == assets.resolve():
            self.root = ctx.cfg.paths.home / "skills"
            if self.root.resolve() == assets.resolve():
                raise ValueError("Skills profile and bundled library share a directory")
        self.root.mkdir(parents=True, exist_ok=True)
        self.excluded = frozenset() if self._language() == "ru" else RUSSIAN_SKILLS
        sync_bundled(self.bundled, self.root, missing_only=True, previous_guides=PREVIOUS_GUIDES,
                     exclude=self.excluded)
        self.library = Library(self.root, log=self.log, exclude=self.excluded)
        self.stock = Library(self.bundled, log=self.log, exclude=self.excluded)

        self.app = None
        try:
            self.store.db.executescript(FEEDBACK_SCHEMA)
        except Exception as error:                       # noqa: BLE001
            self.log.warning("таблица отзывов о навыках не создана: %s", error)

        self.assessments = Assessments(LOADED_TTL)
        self._suggested: dict[tuple[str, str, str, HookReceipt | None], float] = {}

        self._loaded_at: dict[tuple[str, str, str], float] = {}

        self._long_work: dict[tuple[str, str], tuple[int, bool, float]] = {}
        self._nudged: dict[str, float] = {}

    def mark_loaded(self, name: str, scope: str = "") -> None:
        """Record that the skill was read during this conversation."""
        self._remember(self._loaded_at, (scope or self._scope(), current_session(), name))

    @staticmethod
    def _remember(history, key):
        now = time.time()
        if len(history) >= 256:
            for old, stamp in history.copy().items():
                if now - stamp >= LOADED_TTL and history.get(old) == stamp:
                    history.pop(old, None)
        history[key] = now

    def loaded_recently(self, name: str, scope: str = "",
                        ttl: float = LOADED_TTL, *, session: str | None = None) -> bool:
        """Check whether this conversation used the skill within the last ttl seconds."""
        now = time.time()
        here = scope or self._scope()
        when = self._loaded_at.get((here, current_session() if session is None else session, name))
        return when is not None and now - when < ttl

    @staticmethod
    def _can_load(ev) -> bool:
        offered = ev.get("tools")
        return (current_role() == "admin" and ev.get("role", "admin") == "admin"
                and (offered is None or "skill_load" in offered))

    def _language(self) -> str:
        return profile_locale(getattr(getattr(self, "ctx", None), "cfg", None))

    def _scope(self) -> str:
        from ely.core.scope import current_scope
        try:
            return current_scope()
        except Exception as fault:
            quiet.warn(_log, "plugin._scope: %s", fault)
            return "default"

    @hook("turn.start", priority=7)
    def suggest_skill(self, ev) -> None:

        if not self._can_load(ev):
            return
        text = str(ev.get("text") or "")
        human = human_words(text)
        if not enough_text(human):
            return

        scope = str(ev.get("scope") or "") or self._scope()

        session = str(ev.get("session") or current_session())
        if self._game_event(scope, session, suggestion=True):
            return
        try:
            ready = [s for s in self.all() if s.stage in ("tested", "core")]
            previous = self._suggested_here(scope, session)
            card, names = build_hint(ready, human, previous, self._language())
            if not card and not ev.get("warm"):
                card, names = self.semantic_hint(human, scope, previous)
        except Exception as error:
            self.log.warning("подсказчик навыков споткнулся: %s", error)
            return
        if not card:
            return
        for name in names:
            self._remember(self._suggested, (scope, session, name, getattr(ev, "receipt", None)))
        ev.data["text"] = card + text

    @hook("tool.post", priority=70)
    def suggest_by_tool(self, ev) -> None:

        if not self._can_load(ev) or not ev.get("ok") or "result" not in ev.data:
            return
        scope = str(ev.get("scope") or "") or self._scope()

        session = str(ev.get("session") or current_session())
        if self._game_event(scope, session, suggestion=True):
            return
        try:
            candidates = tool_skill_candidates(str(ev.get("tool") or ""),
                                               dict(ev.get("args") or {}))
        except Exception as fault:
            quiet.warn(_log, "plugin.suggest_by_tool: %s", fault)
            return
        ready = {s.name for s in self.all() if s.stage in ("tested", "core")}
        previous = self._suggested_here(scope, session)
        found = [pair for pair in candidates
                 if pair[0] in ready
                 and not self.loaded_recently(pair[0], scope, session=session)
                 and pair[0] not in previous]
        if not found:
            return
        card = format_tool_hint(found, self._language())
        for name, _why in found:
            self._remember(self._suggested, (scope, session, name, getattr(ev, "receipt", None)))
        ev.data["result"] = str(ev.get("result") or "") + "\n" + card

    @hook("prompt.build", priority=66)
    def remind_loaded(self, ev) -> None:

        if not self._can_load(ev):
            return
        scope = str(ev.get("scope") or "") or self._scope()
        now = time.time()

        session = str(ev.get("session") or current_session())
        if self._game_event(scope, session):
            return
        fresh = {name: when
                 for (owner, sid, name), when in self._loaded_at.copy().items()
                 if owner == scope and sid == session and now - when < LOADED_TTL}
        if not fresh:
            return
        lines = []
        labels = pack(self._language())["prompt"]
        for name in sorted(fresh, key=lambda n: fresh[n], reverse=True)[:3]:
            skill = self.find(name)
            if skill is None or skill.stage == "draft":
                continue
            contract = contract_of(skill.body, limit=3)
            detail = " · ".join(contract) if contract else labels["skill_review"]
            lines.append(f"- {name} · {detail}")
        if lines:
            ev.data.setdefault("tail", []).append(
                "## " + labels["skill_active"] + "\n" + "\n".join(lines))

        offered = ev.get("tools")
        if ev.get("warm") or (offered is not None and "skill_feedback" not in offered):
            return
        pending = self.assessments.take_prompt(scope, session)
        if pending:
            self.library.invalidate()
        for name, revision in pending:
            skill = self.find(name)
            if skill and skill.stage != "draft" and skill.revision == revision:
                ev.data.setdefault("tail", []).append(
                    labels["skill_assessment"].format(name=name))

    @hook("turn.end", priority=85)
    def notice_long_work(self, ev) -> None:

        turn = ev.get("turn")
        scope = str(ev.get("scope") or "")
        if not self._can_load(ev) or turn is None or not scope:
            return
        calls = int(getattr(turn, "tool_calls", 0) or 0)
        stopped = str(getattr(turn, "stopped", "") or "")
        session = str(ev.get("session") or current_session())
        if self._game_event(scope, session):
            return
        self.assessments.finish(scope, session,
                                str(ev.get("turn_id") or ""), calls > 1, stopped=bool(stopped))
        if calls < LONG_WORK_CALLS or stopped:
            return
        if time.time() - self._nudged.get(scope, 0.0) < NUDGE_EVERY:
            return
        now = time.time()
        used_skill = any(owner == scope and sid == session and now - when < LOADED_TTL
                         for (owner, sid, _), when in self._loaded_at.copy().items())
        for key, (_, _, expires) in self._long_work.copy().items():
            if expires <= now:
                self._long_work.pop(key, None)
        self._long_work[scope, session] = (calls, used_skill, now + LOADED_TTL)

    @hook("prompt.build", priority=65)
    def offer_skill(self, ev) -> None:

        if ev.get("warm") or not self._can_load(ev):
            return
        scope = str(ev.get("scope") or "")
        session = str(ev.get("session") or current_session())
        if self._game_event(scope, session):
            return
        found = self._long_work.get((scope, session))
        if found is None:
            return
        calls, used_skill, expires = found
        now = time.time()
        if now >= expires or now - self._nudged.get(scope, 0.0) < NUDGE_EVERY:
            self._long_work.pop((scope, session), None)
            return
        tool = "skill_update" if used_skill else "skill_write"
        if ev.get("tools") is not None and tool not in ev.get("tools"):
            return
        if not self._long_work.pop((scope, session), None):
            return
        self._nudged[scope] = now
        label = "skill_revise" if used_skill else "skill_capture"
        ev.data.setdefault("tail", []).append(pack(self._language())["prompt"][label].format(calls=calls))

    def _game_event(self, scope: str, session: str, *, suggestion: bool = False) -> bool:
        from ely.core.store import is_game_session

        if is_game_session(scope) or is_game_session(session):
            return True
        # Legacy skill suggestions can receive an opaque session ID at the table.
        return (suggestion or not session) and self._at_table(scope)

    def _at_table(self, scope: str) -> bool:
        from ely.core.scope import active_table

        return active_table(getattr(getattr(self, "app", None), "registry", None), scope)

    def _suggested_here(self, scope: str = "", session: str | None = None) -> set[str]:
        """List skills recently suggested or used in this conversation."""
        here = scope or self._scope()
        now = time.time()
        session = current_session() if session is None else session
        return {name for (owner, sid, name, receipt), when in self._suggested.copy().items()
                if owner == here and sid == session and now - when < LOADED_TTL
                and (receipt is None or receipt.merged)}

    def health(self) -> tuple[bool, str]:
        by_stage = dict.fromkeys(STAGES, 0)
        for skill in self.all():
            by_stage[skill.stage] += 1
        dupes = self.library.duplicates()
        line = (f"черновиков {by_stage['draft']}, "
                f"одобрено {by_stage['tested'] + by_stage['core']}")
        if dupes:
            line += f"; дублей {len(dupes)}: {', '.join(sorted(dupes)[:4])}"
        return True, line

    def sync(self) -> int:
        return sync_bundled(self.bundled, self.root, exclude=self.excluded)

    def all(self) -> list[Skill]:
        return self.library.all()

    def find(self, name: str) -> Skill | None:
        return self.library.find(name)

    def drafts(self) -> list[Skill]:
        return [s for s in self.all() if s.stage == "draft"]

    def index_block(self) -> str:

        ready = [s for s in self.all() if s.stage in ("tested", "core")]
        if not ready:
            return ""
        ready.sort(key=lambda s: (s.stage != "core", s.name))
        lines: list[str] = []
        used = 0
        rest: list[str] = []
        locale = self._language()
        terms = pack(locale)["skill_terms"]
        stock = getattr(self, "stock", None)
        for skill in ready:
            original = stock.find(skill.name) if stock and skill.name in terms else None
            trigger = skill.trigger
            if original and original.description == skill.description:
                trigger = ", ".join(word.strip() for word in terms[skill.name].split(","))
            line = f"- {skill.name} — {trigger}"
            if rest or used + len(line) > INDEX_BUDGET:
                rest.append(skill.name)
                continue
            lines.append(line)
            used += len(line)
        if rest:

            lines.append("- " + pack(self._language())["prompt"]["skill_more"] + " · " + ", ".join(rest))
        return "\n".join(lines)

    @tool("Read one relevant skill at a time. Supply a section heading to read only that part of a "
          "long guide.",
          core=True)
    def skill_load(self, name: str, section: str = "") -> str:
        self.library.invalidate()
        skill = self.find(name) or self._fuzzy(name)
        if skill is None and "_" in name:

            return (f"«{name}» похоже на ИНСТРУМЕНТ, а не на навык (навыки "
                    f"пишутся через дефис). Вызови его как инструмент; точное "
                    f"имя не знаешь — tool_search.")
        if skill is None:
            near = self._nearest(name)
            return (f"нет навыка «{name}»"
                    + (f". Похожие: {', '.join(near)}" if near else
                       ". Посмотреть все: skill_search"))

        scope = self._scope()
        self._remember(self._suggested, (scope, current_session(), skill.name, None))
        self.mark_loaded(skill.name)
        tools = list(skill.tools)
        registry = getattr(self.app, "registry", None)
        can_rate = (
            skill.stage != "draft"
            and (registry is None or "skill_feedback" in registry.tools)
            and self.assessments.loaded(scope, skill.name, skill.revision)
        )
        if can_rate and "skill_feedback" not in tools:
            tools.append("skill_feedback")
        if tools:
            requested = tools if registry is None else [name for name in tools if name in registry.tools]
            if requested:
                self._require_context().bus.emit("tools.activate", names=requested, scope=scope, session=current_session())
        self.store.touch_skill(skill.name)

        body = skill.body
        if section.strip():
            part = skill.section(section)
            if part:
                body = part
            else:
                body = (f"[раздела «{section}» нет. Разделы: "
                        f"{'; '.join(skill.sections()) or 'заголовков нет'}]"
                        f"\n\n{skill.body}")

        if skill.name == "gm-campaign" and not section.strip():
            game = pack(self._language())["game"]
            controls = ("btn_new_party", "btn_sit", "btn_leave", "btn_table", "btn_ask",
                        "btn_add_hero", "btn_clock", "btn_wardrobe", "table_apply")
            body += "\n\nTelegram · " + " · ".join(game[key] for key in controls)
        contract = contract_of(body)
        head = ""
        if contract:
            head = "Key steps\n" + "\n".join(
                f"  {i}. {c}" for i, c in enumerate(contract, 1)
            ) + "\n\n"
        title = f"# {skill.name}"
        if skill.stage == "draft":
            tag = "ЧЕРНОВИК" if self._language() == "ru" else "DRAFT"
            title += f" ({tag})\n\nThis draft awaits approval. Treat it as advice and report problems."
        text = f"{title}\n\n{head}{body}"
        nav = ""
        if skill.tokens > TOKENS_ADVICE and skill.sections():
            nav = (f"\n\n---\nAbout {skill.tokens} tokens. Use section= to read one part.\n"
                   "Sections: " + ", ".join(skill.sections()[:12]))
        return text + nav + self._footer(skill, can_rate=can_rate)

    def _fuzzy(self, name: str):

        norm = (name.strip().lower().replace(" ", "-")
                .removesuffix(".md").removesuffix("-md"))
        skill = self.find(norm)
        if skill is not None:
            return skill
        if len(norm) < 6:
            return None
        return next((s for s in self.all()
                     if s.name.startswith(norm) or norm.startswith(s.name)),
                    None)

    def _footer(self, skill: Skill, *, can_rate: bool = False) -> str:
        """List attached files, related skills and available tools."""
        lines: list[str] = []
        files = skill.files()
        if files:
            shown = files[:20]
            lines.append(f"Supporting files in {skill.folder}. Read with read_file when available.")
            lines += [f"  {rel} ({size // 1024 or 1} KiB)" for rel, size in shown]
            if len(files) > len(shown):
                lines.append(f"  …more files: {len(files) - len(shown)}")
        if skill.requires:
            lines.append("Related skills: " + ", ".join(skill.requires)
                         + ". Load these if needed.")
        if skill.tools:
            ui = pack(self._language())["prompt"]
            registered = set(self.ctx_tools())
            for key, present in (("skill_requested", True), ("skill_missing", False)):
                names = [name for name in skill.tools if (name in registered) == present]
                if names:
                    lines.append(ui[key] + " " + ", ".join(names))
        if can_rate:
            lines.append(pack(self._language())["prompt"]["skill_assessment"].format(name=skill.name))
        return "\n\n---\n" + "\n".join(lines)

    def _nearest(self, name: str) -> list[str]:
        low = name.lower()
        near = [s.name for s in self.all() if low[:5] and low[:5] in s.name.lower()]
        if not near:
            near = [s.name for s in sorted(
                self.all(), key=lambda s: -overlap(name, f"{s.name} {s.description}"))
                if overlap(name, f"{s.name} {s.description}") > 0]
        return near[:5]

    @tool("Search skill names, descriptions and tags by topic before loading a guide.")
    def skill_search(self, query: str = "", limit: int = 10) -> str:
        ready = [s for s in self.all() if s.stage != "draft"]
        if not query.strip():
            found = sorted(ready, key=lambda s: s.name)
        else:

            terms = pack(self._language())["skill_terms"]
            scored = []
            for skill in ready:
                aliases = terms.get(skill.name, "")
                match = best_match(query, [word.strip() for word in aliases.split(",")])
                score = (3 * overlap(query, f"{skill.name.replace('-', ' ')} "
                                            f"{' '.join(skill.tags)} {aliases}")
                         + (1 + min(len(match), 40) / 40 if match else 0)
                         + 2 * overlap(query, skill.description)
                         + 0.5 * overlap(query, skill.body[:4000]))
                if score > 0:
                    scored.append((score, skill))
            scored.sort(key=lambda pair: (-pair[0], pair[1].name))
            found = [skill for _score, skill in scored]
        if not found:
            return f"по «{query}» ничего. Всего навыков: {len(self.all())}"
        return "\n".join(f"{s.name} [{s.stage}] — {s.short}"
                         for s in found[:max(1, int(limit))])

    @tool("Save a reusable procedure as a draft skill. Supply steps, tags, required tools and "
          "dependencies. Omit private data.",
          risk=Risk.WRITE)
    def skill_write(self, name: str, description: str, body: str,
                    tags: str = "", tools: str = "", requires: str = "") -> str:
        name = name.strip().lower().replace(" ", "-")
        if not NAME_RX.match(name):
            return ("имя латиницей, через дефис, 3–40 символов: "
                    "например «llama-server-tuning»")
        if len(description) < 40:
            return ("описание слишком короткое. По нему решают, грузить навык "
                    "или нет, поэтому в нём должно быть видно, когда он нужен")
        if len(body.split()) < 60:
            return ("тело навыка короче шестидесяти слов — это заметка, "
                    "а не навык. Положи в базу знаний через kb_add")
        if existing := self.find(name):
            return (f"навык «{name}» уже есть ({existing.stage}). "
                    f"Обнови его через skill_update, а не плоди копии")
        meta = {"description": description.strip(), "stage": "draft",
                "tags": tags.strip(), "author": "eliza",
                "created": time.strftime("%Y-%m-%d")}
        if tools.strip():
            meta["tools"] = tools.strip()
        if requires.strip():
            meta["requires"] = requires.strip()
        self.library.create(name, meta, body.strip(), where="agent")
        self._require_context().bus.emit("skill.drafted", name=name, description=description)
        created = self.find(name)
        advice = ""
        if created is not None:
            issues = [i for i in lint(created, set(self.ctx_tools()),
                                      {s.name.lower() for s in self.all()})
                      if i[0] == ERROR]
            if issues:
                advice = "\nЗамечания: " + "; ".join(t for _l, t in issues)
        return (f"черновик «{name}» записан. В работу он пойдёт после "
                f"одобрения — скажи пользователю, что появился новый навык.{advice}")

    @tool("Revise a skill. Editing an approved guide returns it to draft for review.",
          risk=Risk.WRITE)
    def skill_update(self, name: str, body: str, description: str = "") -> str:
        skill = self.find(name)
        if skill is None:
            return f"нет навыка «{name}»"
        if len(body.split()) < 20:
            return ("новое тело почти пустое — это похоже на ошибку, а не на "
                    "правку. Пришли навык целиком")
        meta = {"stage": "draft", "updated": time.strftime("%Y-%m-%d")}
        if description.strip():
            meta["description"] = description.strip()
        self.library.write(skill, meta=meta, body=body.strip(), reason="элиза")
        return (f"«{name}» обновлён и снова стал черновиком: правки тоже "
                f"надо проверить перед тем, как работать по ним. Прежняя "
                f"версия лежит в истории.")

    @tool("Record whether a recently loaded skill helped with actual work and give a short reason.", risk=Risk.SAFE)
    def skill_feedback(self, name: str, helped: bool, note: str = "") -> str:
        self.library.invalidate()
        skill = self.find(name)
        if skill is None:
            return f"нет навыка «{name}»"
        if skill.stage == "draft":
            return "Draft skills cannot be rated."
        return self.assessments.record(self.store, self._scope(), skill.name, helped, note, skill.revision)

    def feedback(self, name: str = "") -> dict[str, dict]:
        """Summarize feedback by skill name with helped, missed and notes fields."""
        sql = "SELECT name, helped, note, ts FROM skill_feedback"
        args: tuple = ()
        if name:
            sql += " WHERE name=?"
            args = (name,)
        out: dict[str, dict] = {}
        try:
            rows = self.store.db.execute(sql + " ORDER BY ts DESC", args).fetchall()
        except Exception as error:                       # noqa: BLE001
            self.log.warning("отзывы о навыках не прочитались: %s", error)
            return out
        for row in rows:
            item = out.setdefault(row["name"], {"helped": 0, "missed": 0,
                                                "notes": []})
            item["helped" if row["helped"] else "missed"] += 1
            if row["note"] and len(item["notes"]) < 5:
                item["notes"].append(("+" if row["helped"] else "−") + " "
                                     + row["note"])
        return out

    @tool("Check one skill or all skills for structural problems that affect discovery or use.", risk=Risk.SAFE)
    def skill_check(self, name: str = "") -> str:
        skills = [self.find(name)] if name.strip() else self.all()
        if name.strip() and skills[0] is None:
            return f"нет навыка «{name}»"
        tools = set(self.ctx_tools())
        known = {s.name.lower() for s in self.all()}
        parts = [report(s, lint(s, tools, known)) for s in skills if s]
        dupes = self.library.duplicates()
        if dupes and not name.strip():
            parts.append("Дубли (берётся первый):\n" + "\n".join(
                f"  {n}: " + " | ".join(str(p) for p in paths)
                for n, paths in sorted(dupes.items())))
        clean = sum(1 for p in parts if p.endswith("замечаний нет"))
        if not name.strip():
            parts = [p for p in parts if not p.endswith("замечаний нет")]
            parts.insert(0, f"Навыков {len(skills)}, без замечаний {clean}.")
        return "\n".join(parts)

    def issues(self, skill: Skill) -> list[tuple[str, str]]:
        """Return validation findings for one skill to the panel and menu."""
        return lint(skill, set(self.ctx_tools()) or None,
                    {s.name.lower() for s in self.all()})

    def ctx_tools(self) -> list[str]:
        """Collect system tool names for skill validation."""
        registry = getattr(getattr(self, "app", None), "registry", None)
        if registry is not None:
            return list(registry.tools)
        return []

    @tool("List skills, review stages, usage and feedback.")
    def skill_stats(self) -> str:
        stats = {s["name"]: s["loads"] for s in self.store.skill_stats()}
        votes = self.feedback()
        skills = self.all()
        if not skills:
            return "навыков пока нет"
        unassessed = sorted((s.name for s in skills if s.stage != "draft" and stats.get(s.name)
                             and s.name not in votes), key=lambda n: (-stats[n], n))
        total = sum(v["helped"] + v["missed"] for v in votes.values())
        lines = [f"Загрузок {sum(stats.values())}, самооценок {total}. Загрузка не доказывает пользу."]
        if unassessed:
            lines.append("Читали без оценки — " + ", ".join(unassessed[:5]))
        for skill in sorted(skills, key=lambda s: (s.stage, s.name)):
            loads = stats.get(skill.name, 0)
            vote = votes.get(skill.name)
            mark = (f", помог {vote['helped']}/{vote['helped'] + vote['missed']}"
                    if vote else "")
            lines.append(f"{skill.name} [{skill.stage}] — обращений {loads}{mark}"
                         + (f", {skill.short}" if skill.short else ""))
        unused = [s.name for s in skills
                  if s.stage != "draft" and not stats.get(s.name)]
        if unused:
            lines.append(f"\nНи разу не пригодились по счётчику загрузок: {', '.join(unused[:8])}. "
                         "Проверь теги и примеры запросов.")
        return "\n".join(lines)

    def promote(self, name: str, stage: str = "tested") -> str:

        skill = self.find(name)
        if skill is None:
            return f"нет навыка «{name}»"
        if stage not in STAGES:
            return f"ступень бывает: {', '.join(STAGES)}"

        self.library.write(skill, meta={"stage": stage}, reason=f"ступень-{stage}")
        if (after := self.find(name)) is None or after.stage != stage:
            return f"«{name}»: ступень не записалась, правь вручную"
        self.log.info("навык %s переведён в %s", name, stage)
        return f"«{name}» теперь {stage}"

    def edit(self, name: str, body: str, description: str = "",
             tags: str | None = None, tools: str | None = None) -> str:

        skill = self.find(name)
        if skill is None:
            return f"нет навыка «{name}»"
        meta: dict = {"updated": time.strftime("%Y-%m-%d")}
        if description.strip():
            meta["description"] = description.strip()
        if tags is not None:
            meta["tags"] = tags
        if tools is not None:
            meta["tools"] = tools
        self.library.write(skill, meta=meta, body=body.strip() or skill.body,
                           reason="человек")
        return f"«{name}» сохранён, ступень прежняя: {skill.stage}"

    def create(self, name: str, description: str, body: str,
               tags: str = "", stage: str = "tested") -> str:
        """Activate a user-authored skill immediately when the user requests it."""
        name = name.strip().lower().replace(" ", "-")
        if not NAME_RX.match(name):
            return "имя латиницей, через дефис, 3–40 символов"
        if self.find(name):
            return f"навык «{name}» уже есть"
        self.library.create(name, {
            "description": description.strip(),
            "stage": stage if stage in STAGES else "tested",
            "tags": tags.strip(), "author": "человек",
            "created": time.strftime("%Y-%m-%d")}, body.strip(), where="")
        return f"«{name}» создан"

    def history(self, name: str) -> list[dict]:
        return [{"version": p.stem, "size": p.stat().st_size}
                for p in self.library.history(name)]

    def rollback(self, name: str, version: str) -> str:
        return self.library.rollback(name, version)

    def drop(self, name: str) -> str:
        skill = self.find(name)
        if skill is None:
            return f"нет навыка «{name}»"
        where = self.library.trash(skill)
        if where is None:
            return f"«{name}» не удалён: каталог не переносится"
        return f"«{name}» удалён (лежит в {where.parent.name}/{where.name})"
