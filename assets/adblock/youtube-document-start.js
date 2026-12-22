(function () {
  'use strict';

  try {
    var host = String(location.hostname || '').toLowerCase();
    if (host !== 'youtube.com' && !host.endsWith('.youtube.com') &&
        host !== 'youtube-nocookie.com' && !host.endsWith('.youtube-nocookie.com')) return;
    if (window.__YTCarBraveDocumentStart) return;
    window.__YTCarBraveDocumentStart = {
      version: 1,
      fetchResponses: 0,
      xhrResponses: 0,
      prunedProperties: 0
    };

    function endpointKind(value) {
      var url = '';
      try { url = String(value && value.url ? value.url : value || ''); } catch (ignored) {}
      if (!url) return '';
      if (!/(^|\/\/)([^/]*\.)?(youtube\.com|youtubei\.googleapis\.com)\//i.test(url)) return '';
      var match = url.match(/\/youtubei\/v1\/(player|next|browse|get_watch|playlist|reel_watch_sequence)(?:[/?#]|$)/i);
      return match ? match[1].toLowerCase() : '';
    }

    function removeProperty(object, key) {
      if (!Object.prototype.hasOwnProperty.call(object, key)) return;
      try {
        delete object[key];
        window.__YTCarBraveDocumentStart.prunedProperties++;
      } catch (ignored) {}
    }

    function pruneTree(value, keys, depth, budget) {
      if (!value || typeof value !== 'object' || depth > 18 || budget.count > 18000) return;
      budget.count++;

      if (Array.isArray(value)) {
        for (var i = 0; i < value.length && budget.count <= 18000; i++) {
          pruneTree(value[i], keys, depth + 1, budget);
        }
        return;
      }

      var names;
      try { names = Object.keys(value); } catch (ignored) { return; }
      for (var n = 0; n < names.length && budget.count <= 18000; n++) {
        var key = names[n];
        if (keys[key]) {
          removeProperty(value, key);
          continue;
        }
        if (key === 'adClientParams' && value[key] && typeof value[key] === 'object') {
          removeProperty(value[key], 'isAd');
        }
        pruneTree(value[key], keys, depth + 1, budget);
      }
    }

    function sanitize(value, kind) {
      if (!value || typeof value !== 'object') return value;
      var keys;
      if (kind === 'player' || kind === 'get_watch' || kind === 'playlist') {
        keys = {
          playerAds: true,
          adPlacements: true,
          adSlots: true,
          adBreakHeartbeatParams: true
        };
      } else {
        keys = {
          adSlotRenderer: true,
          adPlacements: true,
          adSlots: true
        };
      }

      pruneTree(value, keys, 0, {count: 0});
      return value;
    }

    function filteredText(text, kind) {
      if (typeof text !== 'string' || !text) return text;
      try {
        var value = JSON.parse(text);
        return JSON.stringify(sanitize(value, kind));
      } catch (ignored) {
        return text;
      }
    }

    if (typeof window.fetch === 'function') {
      var nativeFetch = window.fetch;
      window.fetch = function () {
        var args = arguments;
        var kind = endpointKind(args[0]);
        var promise = nativeFetch.apply(this, args);
        if (!kind || !promise || typeof promise.then !== 'function') return promise;

        return promise.then(function (response) {
          if (!response || typeof response.clone !== 'function') return response;
          var nativeJson = response.json;
          var nativeText = response.text;
          var nativeClone = response.clone;

          try {
            if (typeof nativeJson === 'function') {
              response.json = function () {
                return nativeJson.apply(this, arguments).then(function (data) {
                  window.__YTCarBraveDocumentStart.fetchResponses++;
                  return sanitize(data, kind);
                });
              };
            }
            if (typeof nativeText === 'function') {
              response.text = function () {
                return nativeText.apply(this, arguments).then(function (text) {
                  window.__YTCarBraveDocumentStart.fetchResponses++;
                  return filteredText(text, kind);
                });
              };
            }
            response.clone = function () {
              var clone = nativeClone.apply(this, arguments);
              return wrapFetchResponse(clone, kind);
            };
          } catch (ignored) {}
          return response;
        });
      };
    }

    function wrapFetchResponse(response, kind) {
      if (!response) return response;
      var nativeJson = response.json;
      var nativeText = response.text;
      var nativeClone = response.clone;
      try {
        if (typeof nativeJson === 'function') {
          response.json = function () {
            return nativeJson.apply(this, arguments).then(function (data) {
              window.__YTCarBraveDocumentStart.fetchResponses++;
              return sanitize(data, kind);
            });
          };
        }
        if (typeof nativeText === 'function') {
          response.text = function () {
            return nativeText.apply(this, arguments).then(function (text) {
              window.__YTCarBraveDocumentStart.fetchResponses++;
              return filteredText(text, kind);
            });
          };
        }
        response.clone = function () {
          return wrapFetchResponse(nativeClone.apply(this, arguments), kind);
        };
      } catch (ignored) {}
      return response;
    }

    if (typeof window.XMLHttpRequest === 'function') {
      var xhrPrototype = XMLHttpRequest.prototype;
      var nativeOpen = xhrPrototype.open;
      var nativeResponse = Object.getOwnPropertyDescriptor(xhrPrototype, 'response');
      var nativeResponseText = Object.getOwnPropertyDescriptor(xhrPrototype, 'responseText');

      xhrPrototype.open = function (method, url) {
        try { this.__ytcarBraveAdUrl = String(url || ''); } catch (ignored) {}
        return nativeOpen.apply(this, arguments);
      };

      if (nativeResponse && typeof nativeResponse.get === 'function' && nativeResponse.configurable) {
        try {
          Object.defineProperty(xhrPrototype, 'response', {
            configurable: true,
            enumerable: nativeResponse.enumerable,
            get: function () {
              var value = nativeResponse.get.call(this);
              var kind = endpointKind(this.__ytcarBraveAdUrl);
              if (!kind) return value;
              if (value && typeof value === 'object') {
                window.__YTCarBraveDocumentStart.xhrResponses++;
                return sanitize(value, kind);
              }
              if (typeof value === 'string') {
                window.__YTCarBraveDocumentStart.xhrResponses++;
                return filteredText(value, kind);
              }
              return value;
            },
            set: nativeResponse.set
          });
        } catch (ignored) {}
      }

      if (nativeResponseText && typeof nativeResponseText.get === 'function' && nativeResponseText.configurable) {
        try {
          Object.defineProperty(xhrPrototype, 'responseText', {
            configurable: true,
            enumerable: nativeResponseText.enumerable,
            get: function () {
              var value = nativeResponseText.get.call(this);
              var kind = endpointKind(this.__ytcarBraveAdUrl);
              if (!kind) return value;
              window.__YTCarBraveDocumentStart.xhrResponses++;
              return filteredText(value, kind);
            },
            set: nativeResponseText.set
          });
        } catch (ignored) {}
      }
    }
  } catch (error) {
    try { console.warn('[YTCar Brave] document-start filter failed open', error); } catch (ignored) {}
  }
})();