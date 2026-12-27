const path = require('path');
const { getDefaultConfig } = require('expo/metro-config');

// 세금 용어, 할 일, 저장 규칙은 웹과 같은 lib 폴더를 쓴다. 부품(react 등)은 이 폴더 것만 쓴다.
const config = getDefaultConfig(__dirname);
config.watchFolders = [path.resolve(__dirname, '../lib')];
config.resolver.nodeModulesPaths = [path.resolve(__dirname, 'node_modules')];
config.resolver.disableHierarchicalLookup = true;
module.exports = config;
