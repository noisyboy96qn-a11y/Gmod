use adblock::lists::{FilterSet, ParseOptions};
use adblock::request::Request;
use adblock::resources::Resource;
use adblock::Engine;
use jni::objects::{JByteArray, JClass, JString};
use jni::sys::{jboolean, jbyteArray, jlong, jstring};
use jni::JNIEnv;
use serde_json::json;
use std::sync::RwLock;

struct EngineHandle {
    engine: Engine,
}

fn handle_from(ptr: jlong) -> Option<&'static RwLock<EngineHandle>> {
    if ptr == 0 {
        return None;
    }
    Some(unsafe { &*(ptr as *const RwLock<EngineHandle>) })
}

#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeCreate(
    _env: JNIEnv,
    _class: JClass,
) -> jlong {
    let engine = Engine::default();
    let handle = Box::new(RwLock::new(EngineHandle { engine }));
    Box::into_raw(handle) as jlong
}

#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeDestroy(
    _env: JNIEnv,
    _class: JClass,
    ptr: jlong,
) {
    if ptr != 0 {
        unsafe {
            drop(Box::from_raw(ptr as *mut Mutex<EngineHandle>));
        }
    }
}

/// Loads full filter list text (can be multiple lists joined with `\n`).
#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeLoadFilterList<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    ptr: jlong,
    rules: JString<'local>,
) -> jboolean {
    let result = (|| -> anyhow::Result<()> {
        let handle = handle_from(ptr).ok_or_else(|| anyhow::anyhow!("null engine"))?;
        let mut guard = handle.write().map_err(|_| anyhow::anyhow!("lock poisoned"))?;
        let rules: String = env.get_string(&rules)?.into();
        let mut set = FilterSet::new(false);
        set.add_filter_list(rules, ParseOptions::default());
        guard.engine = Engine::new_with_filter_set(set);
        Ok(())
    })();

    match result {
        Ok(()) => jni::sys::JNI_TRUE,
        Err(e) => {
            let _ = env.throw_new("java/lang/RuntimeException", format!("{e:#}"));
            jni::sys::JNI_FALSE
        }
    }
}

/// Checks a single network request against the loaded filters.
/// Returns JSON: `{"matched":bool,"important":bool,"redirect":string|null,
/// "rewritten_url":string|null,"exception":bool}`.
#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeCheckNetworkUrls<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    ptr: jlong,
    url: JString<'local>,
    source_url: JString<'local>,
    request_type: JString<'local>,
    method: JString<'local>,
) -> jstring {
    let result = (|| -> anyhow::Result<String> {
        let handle = handle_from(ptr).ok_or_else(|| anyhow::anyhow!("null engine"))?;
        let guard = handle.read().map_err(|_| anyhow::anyhow!("lock poisoned"))?;
        let url: String = env.get_string(&url)?.into();
        let source_url: String = env.get_string(&source_url)?.into();
        let request_type: String = env.get_string(&request_type)?.into();
        let method: String = env.get_string(&method)?.into();

        let request = Request::new(&url, &source_url, &request_type, &method)?;
        let res = guard.engine.check_network_request(&request);
        let mut map = serde_json::Map::new();
        map.insert("matched".into(), json!(res.should_block()));
        map.insert("important".into(), json!(res.important));
        map.insert("redirect".into(), json!(res.redirect));
        map.insert("rewritten_url".into(), json!(res.rewritten_url));
        map.insert("exception".into(), json!(res.exception.is_some()));
        Ok(serde_json::Value::Object(map).to_string())
    })();

    match result {
        Ok(s) => env
            .new_string(&s)
            .map(|x| x.into_raw())
            .unwrap_or(std::ptr::null_mut()),
        Err(e) => {
            let _ = env.throw_new("java/lang/RuntimeException", format!("{e:#}"));
            std::ptr::null_mut()
        }
    }
}

/// Loads the scriptlet/redirect resources required by `+js(...)` and `$redirect` rules.
/// `resources_json` is a JSON array of `Resource` objects (see brave/adblock-rust
/// `data/brave/brave-resources.json`).
#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeLoadResources<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    ptr: jlong,
    resources_json: JString<'local>,
) -> jboolean {
    let result = (|| -> anyhow::Result<()> {
        let handle = handle_from(ptr).ok_or_else(|| anyhow::anyhow!("null engine"))?;
        let mut guard = handle.write().map_err(|_| anyhow::anyhow!("lock poisoned"))?;
        let json: String = env.get_string(&resources_json)?.into();
        let resources: Vec<Resource> = serde_json::from_str(&json)?;
        guard.engine.use_resources(resources);
        Ok(())
    })();

    match result {
        Ok(()) => jni::sys::JNI_TRUE,
        Err(e) => {
            let _ = env.throw_new("java/lang/RuntimeException", format!("{e:#}"));
            jni::sys::JNI_FALSE
        }
    }
}

/// Returns cosmetic filtering resources for a page URL as JSON:
/// `{"selectors": [...], "js": "..."}` where `js` is the scriptlet code to inject
/// at document start and `selectors` are the CSS selectors to hide.
#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeGetCosmeticResources<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    ptr: jlong,
    url: JString<'local>,
) -> jstring {
    let result = (|| -> anyhow::Result<String> {
        let handle = handle_from(ptr).ok_or_else(|| anyhow::anyhow!("null engine"))?;
        let guard = handle.read().map_err(|_| anyhow::anyhow!("lock poisoned"))?;
        let url: String = env.get_string(&url)?.into();
        let res = guard.engine.url_cosmetic_resources(&url);
        let selectors: Vec<String> = res.hide_selectors.into_iter().collect();
        Ok(json!({ "selectors": selectors, "js": res.injected_script }).to_string())
    })();

    match result {
        Ok(s) => env
            .new_string(&s)
            .map(|x| x.into_raw())
            .unwrap_or(std::ptr::null_mut()),
        Err(e) => {
            let _ = env.throw_new("java/lang/RuntimeException", format!("{e:#}"));
            std::ptr::null_mut()
        }
    }
}

#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeSerialize(
    env: JNIEnv,
    _class: JClass,
    ptr: jlong,
) -> jbyteArray {
    let bytes = (|| -> anyhow::Result<Vec<u8>> {
        let handle = handle_from(ptr).ok_or_else(|| anyhow::anyhow!("null engine"))?;
        let guard = handle.read().map_err(|_| anyhow::anyhow!("lock poisoned"))?;
        Ok(guard.engine.serialize())
    })()
    .unwrap_or_default();

    env.byte_array_from_slice(&bytes)
        .map(|a| a.into_raw())
        .unwrap_or(std::ptr::null_mut())
}

#[no_mangle]
pub extern "system" fn Java_org_mlm_adblock_AdblockEngine_nativeDeserialize<'local>(
    env: JNIEnv<'local>,
    _class: JClass<'local>,
    ptr: jlong,
    data: JByteArray<'local>,
) -> jboolean {
    let result = (|| -> anyhow::Result<()> {
        let handle = handle_from(ptr).ok_or_else(|| anyhow::anyhow!("null engine"))?;
        let mut guard = handle.write().map_err(|_| anyhow::anyhow!("lock poisoned"))?;
        let bytes = env.convert_byte_array(&data)?;
        let bytes: Vec<u8> = bytes.into_iter().map(|b| b as u8).collect();
        guard.engine.deserialize(&bytes)?;
        Ok(())
    })();

    if result.is_ok() {
        jni::sys::JNI_TRUE
    } else {
        jni::sys::JNI_FALSE
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn engine(rules: &str) -> Engine {
        let mut set = FilterSet::new(false);
        set.add_filter_list(rules.to_string(), ParseOptions::default());
        Engine::new_with_filter_set(set)
    }

    #[test]
    fn engine_supports_concurrent_read_access() {
        fn assert_send_sync<T: Send + Sync>() {}
        assert_send_sync::<Engine>();
    }

    #[test]
    fn method_specific_filter_only_blocks_matching_method() {
        let e = engine("||api.example.com^$method=POST");
        let post = Request::new(
            "https://api.example.com/submit",
            "https://example.com/",
            "xmlhttprequest",
            "POST",
        ).unwrap();
        let get = Request::new(
            "https://api.example.com/submit",
            "https://example.com/",
            "xmlhttprequest",
            "GET",
        ).unwrap();
        assert!(e.check_network_request(&post).should_block());
        assert!(!e.check_network_request(&get).should_block());
    }

    #[test]
    fn blocks_matching_ad() {
        let e = engine("||doubleclick.net^");
        let req =
            Request::new("https://ad.doubleclick.net/footer.js", "https://example.com/", "script", "")
                .unwrap();
        assert!(e.check_network_request(&req).should_block());
    }

    #[test]
    fn allows_benign_request() {
        let e = engine("||doubleclick.net^");
        let req =
            Request::new("https://example.com/logo.png", "https://example.com/", "image", "")
                .unwrap();
        assert!(!e.check_network_request(&req).should_block());
    }

    #[test]
    fn serialize_round_trip() {
        let e = engine("||ads.example.com^");
        let bytes = e.serialize();
        let mut restored = Engine::default();
        restored.deserialize(&bytes).unwrap();
        let req = Request::new(
            "https://ads.example.com/banner.gif",
            "https://example.com/",
            "image",
            "",
        )
        .unwrap();
        assert!(restored.check_network_request(&req).should_block());
    }

    #[test]
    fn cosmetic_resources_and_scriptlets() {
        let data = std::fs::read_to_string("../assets/adblock/resources.json").unwrap();
        let resources: Vec<Resource> = serde_json::from_str(&data).unwrap();

        let mut set = FilterSet::new(false);
        set.add_filter_list(
            "youtube.com##.ytp-ad-module\n\
             youtube.com##+js(trusted-replace-xhr-response, '\"adPlacements\"', '\"no_ads\"', /player/)\n\
             ||ads.example.com^"
                .to_string(),
            ParseOptions::default(),
        );
        let mut engine = Engine::new_with_filter_set(set);
        engine.use_resources(resources);

        let res = engine.url_cosmetic_resources("https://www.youtube.com/watch?v=xyz");
        assert!(
            res.hide_selectors.contains(".ytp-ad-module"),
            "cosmetic hide selector missing: {res:?}"
        );
        assert!(
            !res.injected_script.is_empty(),
            "scriptlet injection should be assembled"
        );
    }
}
