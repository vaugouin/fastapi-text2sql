-- Cached answers written on 2026-12-26 by the three runs of the 100 judge questions, for the ten
-- questions scored wrong with rows on screen (5, 26, 43, 53, 58, 60, 62, 66, 88, 91). READ ONLY.
-- The runs asked with cache read off and cache write on, so the API stored these wrong answers.
-- BY_RUN = 1: the row carries the request id of one of the thirty calls. BY_RUN = 0: another row
-- under the same question hash, or written by a retry; listed for information.
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SELECT ID_ROW, (REQUEST_ID IN (
    '17953495047e472daa43f628d75fcbaf', '7b974372923749d5a628e3f800316964', 'b1a1e99556e242728c6182059000955d',
    'c35b919c54164c94893cf736e1d6a96f', '3c69043e46d2472aa773f47a027d357b', 'b30441924d364b78a28e00acc2061283',
    '9d8d3de124494fcb800e3b0dca36de41', '3d94b26b2cb84fd0947695edcfb526d9', '127ff5fe284c4d3fbb7b6ec321efe342',
    'dab77c8c0b674325858e6a5a4bc04f1c', '679c622de086427d8522841d94387701', '6c07bc2602e840bc84d4dcdb757cd7fc',
    '936bd79658054913a1a631e707a9fb4d', '1c7af9b5c4554efb8d1a1cb9d8a222bb', 'ef3b8e86020445379d3e175fdc350a60',
    '69deb6bef8ca4effb27f27832785d85a', '244b05bc9fd64fca80db54b4fbee72de', 'fa03fe630f0c4084a7cab0660b6a3f93',
    'ba47f7cdefe1428aac3f1e6b96f8d6d7', 'ecfdef61a5164871a888e7fc1151476f', '35574b002ab9453080d1043c92abad1b',
    '2c30e27dacfe4e65ba4964d42e7a2076', '40504abc13484f8284e9f9d7c92067d9', 'f821677db908494f96dea943b5f21621',
    '61036ab4212f41488b91798bf28aa0e3', '2eda701445d94a788e4e44754186681a', 'c02d864373ca4a389b276ca48bfbe916',
    '8a9a11e98ddd4b5080f2cf9b94b3fcc6', '0a4225e012fa423d96251dbf15fb51e3', 'b1f6f981a55b45fb8a6de8a8a8a0a885')) AS BY_RUN,
  IS_ANONYMIZED, UI_LANGUAGE, API_VERSION, DELETED, REQUEST_SOURCE, REQUEST_ID, DAT_CREAT, TIM_UPDATED,
  RESULT_ENTITY, LEFT(QUESTION, 110) AS QUESTION, LEFT(ANSWER, 160) AS ANSWER
FROM T_WC_T2S_CACHE
WHERE REQUEST_ID IN (
    '17953495047e472daa43f628d75fcbaf', '7b974372923749d5a628e3f800316964', 'b1a1e99556e242728c6182059000955d',
    'c35b919c54164c94893cf736e1d6a96f', '3c69043e46d2472aa773f47a027d357b', 'b30441924d364b78a28e00acc2061283',
    '9d8d3de124494fcb800e3b0dca36de41', '3d94b26b2cb84fd0947695edcfb526d9', '127ff5fe284c4d3fbb7b6ec321efe342',
    'dab77c8c0b674325858e6a5a4bc04f1c', '679c622de086427d8522841d94387701', '6c07bc2602e840bc84d4dcdb757cd7fc',
    '936bd79658054913a1a631e707a9fb4d', '1c7af9b5c4554efb8d1a1cb9d8a222bb', 'ef3b8e86020445379d3e175fdc350a60',
    '69deb6bef8ca4effb27f27832785d85a', '244b05bc9fd64fca80db54b4fbee72de', 'fa03fe630f0c4084a7cab0660b6a3f93',
    'ba47f7cdefe1428aac3f1e6b96f8d6d7', 'ecfdef61a5164871a888e7fc1151476f', '35574b002ab9453080d1043c92abad1b',
    '2c30e27dacfe4e65ba4964d42e7a2076', '40504abc13484f8284e9f9d7c92067d9', 'f821677db908494f96dea943b5f21621',
    '61036ab4212f41488b91798bf28aa0e3', '2eda701445d94a788e4e44754186681a', 'c02d864373ca4a389b276ca48bfbe916',
    '8a9a11e98ddd4b5080f2cf9b94b3fcc6', '0a4225e012fa423d96251dbf15fb51e3', 'b1f6f981a55b45fb8a6de8a8a8a0a885')
  OR QUESTION_HASHED IN (
    '1358b4f810db7dcff09f97b5df13c0107ab77ffde73abba56744c5ffef8a6cc3',
    '2d621741695716e19b94efc15048a1e0e3bcec45c5bcafebd1b08342aa0a6785',
    '31ea533a934466bab36fc3d9b6ae2c9ac07efe40a023da6f81ec4cf6c193e75a',
    '5c2d1dc297476352133e48860ba057f01c670c6503a6a103d9adbc8df55f2172',
    '72d18fc75788fc04ecdfd3f252e2b33144fc81b016dc34e99d73cbc84115f681',
    '943c0c5294a75be8cccfac3f283d21955c1d80e7408d3c690cb80d9dcfb777d3',
    'a680c39feb27061327595fdefa53d4f76cf28574179fbb0b582fce84acea1344',
    'ab4b548eebd81a5bb746d14b2431011ef130f6575551002a89952d764023008a',
    'b2932016205c357bd2c8034737cff417d90f5a17b6ecebbabe88b876f9ebba6d',
    'c8048bfe1081e431efc024095432f92f49d3c510c06a9672b29ca9cb8cc0bae4',
    'cd4f384feaed27bda0b09b053c25bf795aeb0994e9b6927f9c2435c511e07103',
    'ed3b6d6402a411ae6aad3568ea06318cd53597f74daf16a072ba31ef5792f5c4')
  OR QUESTION IN ('Movies where the dog dies', 'Is there a sequel to {{Movie_title1}}?',
    'How old was {{Person_name1}} in his first movie?',
    'What was the last film {{Person_name1}} made before his death?',
    'Best {{Serie_genre1}} series of the 2010s')
ORDER BY QUESTION, ID_ROW;
