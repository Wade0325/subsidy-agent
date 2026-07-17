/***********************************************************/
/* 115年度 300億元中央擴大租金補貼資格檢視  js */
/***********************************************************/


$(window).on("load", function () {
    console.log("b1021portal: " + $(".b1021portal").length)
    if ($(".b1021portal").length > 0) {
        $(".b1021portal button").on("click", function () {
            var mode = $(this).data("mode");
            if (mode == "A" || mode == "B") {
                $("#Command").val(mode);
                form1.action = action;
                form1.submit();
            }
            else {
                alert("非預期內容!!");
            }
        });
    }
    else {
        myPageInit();
    }
});
function padLeft(str, len) {
    if (str.length >= len)
        return str;
    else
        return padLeft('0' + str, len);
}
//檢查是否為整數(含0)
function checkInt(str) {
    var re = /^[0-9]+$/;
    return re.test(str);
}
//檢查是否為正浮點數
function checkNumber(str) {
    //return parseFloat(str).toString() != "NaN";
    var re = /^[0-9.]+$/;
    return re.test(str);
}
//取小數點
function formatFloat(num, pos) {
    var size = Math.pow(10, pos);
    return Math.round(num * size) / size;
}

function myPageInit() {
    step1_init();
    setCityTownInfo("臺北市");
    fixRadioInput();
}

function fixRadioInput() {
    $("input[type='radio']").each(function () {
        var id = $(this).attr("id");
        var t = $("label[for='" + id + "']").text();
        $(this).attr("title", t);
    });
}

/** 第一頁 **/
function step1_init() {
    $(".step1").show();
    $(".step2").hide();
    $(".step3").hide();
    /* 加上題號 */
    if ($(".step1 .question").length > 0) {
        var qidx = 0;
        var qidHeader = "s1q";
        $(".step1 .question").each(function () {
            var qid = qidHeader + padLeft((++qidx).toString(), 2);
            $(this).attr("id", qid).attr("data-value", "");
            $("#" + qid + " span.text").before("<span class='qnum'>" + qidx.toString() + "</span>");

            //為選項加上選項id，設定在input 與 label上，並設定按到選項時的處理
            var ridx = 0;
            $("#" + qid + " input[type='radio']").each(function () {
                ridx++;
                var rid = qid + '_' + ridx.toString();
                $(this).attr("id", rid).attr("name", qid);
                $(this).parent().children("label").attr("for", rid);
                $(this).on("click", function () {
                    //選取選項
                    $(this).attr("checked", true);
                    var radioName = $(this).attr("name"); //radioName = 點選的radio選項的題目id
                    $("#" + radioName + " .qitems .qitem").removeClass("ischecked");
                    $(this).parent().addClass("ischecked");
                    $("#" + radioName).attr("data-value", $(this).val());

                    if ($(this).val() == "n") {
                        $("#" + qid + " .alert").show();
                    }
                    else {
                        $("#" + qid + " .alert").hide();
                    }

                    if ($("#" + radioName).hasClass("city")) {
                        setCityTownInfo($(this).val());
                    }
                });
            });

        });
        ///確認送出
        $(".step1 .submit a").on("click", function () {
            step1_check();
            return false;
        });
    }
}
///設定縣市的行政區選項，以及所得限制等資訊
function setCityTownInfo(city) {
    //清除縣市項目設定
    $(".city").attr("data-value", "");
    $(".city .qitems .qitem").removeClass("ischecked");
    $(".city .qitems .qitem input[type='radio']").attr("checked", false);

    //鄉鎮市區的項目
    $(".town .qitems span.qitem").each(function () {
        $(this).remove();
    });

    //清除補貼額度訊息
    $("#incomeLimmitSpan").html("");
    $("#incomeLimite").val("");
    $("#subsidyAmountLv1").val("");
    $("#subsidyAmountLv2").val("");
    $("#subsidyAmountLv3").val("");

    //查找縣市資訊
    var towns = [];
    for (var i = 0; i < cityTownArray.length; i++) {
        if (cityTownArray[i][0] == city) {
            var townName = cityTownArray[i][2];
            towns.push(townName);

            if (towns.length == 1) {
                var a = cityTownArray[i][3];
                $("#incomeLimmitSpan").html(a);
                $("#incomeLimite").val(a);
            }
        }
    }
    if (towns.length == 0) {
        alert("查無「" + city + "」縣市資料");
        $(".city").attr("data-value", "");
        $(".city .qitem").removeClass("ischecked");
    }
    else {
        $(".city").attr("data-value", city);
        $(".city .qitems .qitem input[type='radio']").each(function () {
            if ($(this).val() == city) {
                $(this).attr("checked", true);
                $(this).parent().addClass("ischecked");
            }
        });

        var qid = $(".town").attr("id");
        if (towns.length == 1) {
            $("#" + qid + " .qitems").append("<span class='qitem'><input type='radio' value='1' id='" + rid + "' name='s1q05' /><label for='" + rid + "'>全縣(市)為單一標準，無須選擇行政區</label></span>");
            $("#" + qid + " .qitems .qitem").addClass("ischecked");
            $("#" + qid + " .qitems input[type='radio']").eq(0).attr("checked", true);
            $("#" + qid).attr("data-value", "1");
        }
        else {
            $("#" + qid).attr("data-value", "");
            for (var i = 0; i < towns.length; i++) {
                var rid = qid + (i + 1).toString();
                $("#" + qid + " .qitems").append("<span class='qitem block'><input type='radio' value='" + (i + 1).toString() + "' id='" + rid + "' name='" + qid + "' /><label for='" + rid + "'>"
                    + towns[i]
                    + "</label></span>");
            }
            $("#" + qid + " input[type='radio']").each(function () {
                $(this).on("click", function () {
                    var rqid = $(this).attr("name");
                    $("#" + rqid).attr("data-value", $(this).val());
                    $("#" + rqid + " .qitems .qitem").removeClass("ischecked");
                    $(this).parent().addClass("ischecked");
                });
            });

        }
    }
    //設定Town選項
}

function step1_check() {
    $("#incomeLimmit").val("");
    $("#subsidyAmountLv1").val("");
    $("#subsidyAmountLv2").val("");
    $("#subsidyAmountLv3").val("");
    $("#city").val("");
    $("#townnum").val("");
    $("#town").val("");

    //檢查問題答案
    var err1 = "";
    var err2 = "";
    $(".step1 .question").each(function () {
        if ($(this).hasClass("check")) {
            var v = $(this).attr("data-value");
            if (v == undefined || v == "" || v == "n") {
                err1 += ($("#" + $(this).attr("id") + " .q").text() + "\n");
            }
        }
    });

    if (err1 != "") {
        var msg = "您有尚未作答或不符合申請條件的項目：\n\n" + err1;
        alert(msg);
    }
    else {
        //所得限制與補貼額度
        var city = $(".city").attr("data-value");
        var town = $(".town").attr("data-value");
        for (var i = 0; i < cityTownArray.length; i++) {
            if (cityTownArray[i][0] == city && cityTownArray[i][1] == town) {
                $("#incomeLimmit").val(cityTownArray[i][3]);
                $("#subsidyAmountLv1").val(cityTownArray[i][4]);
                $("#subsidyAmountLv2").val(cityTownArray[i][5]);
                $("#subsidyAmountLv3").val(cityTownArray[i][6]);
                $("#city").val(city);
                $("#townnum").val(cityTownArray[i][1]);
                $("#town").val(cityTownArray[i][2]);
            }
        }
        var family1 = $("#family1").val(); //申請人本人及配偶
        var family2 = $("#family2").val(); //申請人或配偶之未成年子女
        var family3 = $("#family3").val(); //申請人本人或配偶孕有之胎兒
        var family4 = $("#family4").val(); //申請人本人或配偶之受監護人
        if (checkInt(family1) == false || checkInt(family2) == false || checkInt(family3) == false || checkInt(family4) == false) {
            alert("家庭成員人數的輸入需為正整數!!");
        }
        else {
            var ifamily1 = parseInt(family1);
            var ifamily2 = parseInt(family2);
            var ifamily3 = parseInt(family3);
            var ifamily4 = parseInt(family4);
            $("#family").val((ifamily1 + ifamily2 + ifamily3 + ifamily4).toString());
            $("#familyChilds").val((ifamily2 + ifamily3).toString());


            step2_init();
            goToTop("step2");
        }

    }


}

var cityTownArray = [
    ["臺北市", "1", "", "61137", "8000", "5000", "3000"],
    ["新北市", "1", "三重區、土城區、中和區、永和區、汐止區、板橋區、新店區、新莊區、蘆洲區、八里區、三峽區、五股區、林口區、泰山區、淡水區、深坑區、樹林區、鶯歌區", "50700", "5000", "4000", "2400"],
    ["新北市", "2", "三芝區、平溪區、石門區、石碇區、坪林區、金山區、烏來區、貢寮區、瑞芳區、萬里區、雙溪區", "50700", "3600", "3200", "2000"],
    ["新竹縣", "1", "", "46545", "5000", "4000", "2400"],
    ["新竹市", "1", "", "46545", "5000", "4000", "2400"],
    ["桃園市", "1", "", "50304", "5000", "4000", "2400"],
    ["臺中市", "1", "中區、北區、北屯區、西區、西屯區、東區、南區、南屯區、大里區、大雅區、潭子區、龍井區、豐原區、大甲區、太平區、沙鹿區、烏日區", "48231", "5000", "4000", "2400"],
    ["臺中市", "2", "東勢區、神岡區、大安區、大肚區、外埔區、石岡區、后里區、和平區、梧棲區、清水區、新社區、霧峰區", "48231", "3600", "3200", "2000"],
    ["臺南市", "1", "中西區、北區、安平區、東區、南區、永康區、善化區、新市區、安南區、仁德區、安定區、西港區、佳里區、柳營區、麻豆區、新化區、新營區、歸仁區、鹽水區", "46545", "4000", "3600", "2200"],
    ["臺南市", "2", "下營區、將軍區、學甲區、關廟區、七股區、大內區、山上區、六甲區、北門區、左鎮區、玉井區、白河區、官田區、東山區、南化區、後壁區、楠西區、龍崎區", "46545", "3600", "3200", "2000"],
    ["高雄市", "1", "小港區、旗津區、大社區、大寮區、大樹區、仁武區、岡山區、林園區、梓官區、鳥松區、茄萣區、湖內區、路竹區、旗山區、鳳山區、橋頭區、燕巢區、三民區、左營區、前金區、前鎮區、苓雅區、新興區、楠梓區、鼓山區、鹽埕區、永安區、阿蓮區、美濃區、彌陀區", "48120", "4000", "3600", "2200"],
    ["高雄市", "2", "內門區、六龜區、田寮區、甲仙區、杉林區、那瑪夏區、茂林區、桃源區", "48120", "3600", "3200", "2000"],
    ["宜蘭縣", "1", "", "46545", "3600", "3200", "2000"],
    ["嘉義市", "1", "", "46545", "3600", "3200", "2000"],
    ["基隆市", "1", "", "46545", "3600", "3200", "2000"],
    ["臺東縣", "1", "", "46545", "3600", "3200", "2000"],
    ["花蓮縣", "1", "", "46545", "3600", "3200", "2000"],
    ["金門縣", "1", "", "43023", "3600", "3200", "2000"],
    ["澎湖縣", "1", "", "46545", "3600", "3200", "2000"],
    ["苗栗縣", "1", "", "46545", "3600", "3200", "2000"],
    ["彰化縣", "1", "", "46545", "3600", "3200", "2000"],
    ["雲林縣", "1", "", "46545", "3600", "3200", "2000"],
    ["南投縣", "1", "", "46545", "3600", "3200", "2000"],
    ["嘉義縣", "1", "", "46545", "3600", "3200", "2000"],
    ["屏東縣", "1", "", "46545", "3600", "3200", "2000"],
    ["連江縣", "1", "", "43023", "3600", "3200", "2000"]]


function step2_init() {
    $(".step1").hide();
    $(".step2").show();
    $(".step3").hide();
    $("#cityname").html($("#city").val());
    $("#regionname").html($("#town").val());
    $("#family_total").html($("#family").val());
    $("#family_childs").html($("#familyChilds").val());

    var qidx = 0;
    if ($(".step2 .question").length > 0) {
        var qidx = 0;
        var qidHeader = "s2q";
        $(".step2 .question").each(function () {
            var qid = qidHeader + padLeft((++qidx).toString(), 2);
            $(this).attr("id", qid).attr("data-value", "");
            $("#" + qid + " span.text").before("<span class='qnum'>" + qidx.toString() + "</span>");

            //為選項加上選項id，設定在input 與 label上，並設定按到選項時的處理
            var ridx = 0;
            $("#" + qid + " input[type='radio']").each(function () {
                ridx++;
                var rid = qid + '_' + ridx.toString();
                $(this).attr("id", rid).attr("name", qid);
                $(this).parent().children("label").attr("for", rid);
                $(this).on("click", function () {
                    //選取選項
                    $(this).attr("checked", true);
                    var radioName = $(this).attr("name"); //radioName = 點選的radio選項的題目id
                    $("#" + radioName + " .qitems .qitem").removeClass("ischecked");
                    $(this).parent().addClass("ischecked");
                    $("#" + radioName).attr("data-value", $(this).val());

                    if ($(this).val() == "n") {
                        $("#" + qid + " .alert").show();
                    }
                    else {
                        $("#" + qid + " .alert").hide();
                    }
                });
            });

        });
        //設定「社會弱勢」多選項目
        setUnderprivileged2();

        ///確認送出
        $(".step2 .submit a").on("click", function () {
            step2_check();
            return false;
        });
    }
}

function setUnderprivileged2() {
    if ($(".underprivileged2").length > 0) {
        var underprivileged2ID = $(".underprivileged2").attr("id");
        $("#" + underprivileged2ID + " .checkboxList > span.item > input[type='checkbox']").attr("name", underprivileged2ID);
    }
}

function step2_check() {
    var err = "";
    $(".step2 .question.check").each(function () {
        var qid = $(this).attr("id");
        if ($(this).hasClass("underprivileged2")) {
            var underprivileged2 = [];
            $.each($("input[name='" + qid + "']:checked"), function () {
                underprivileged2.push($(this).val());
            });
            if (underprivileged2.length == 0)
                err += "社會弱勢身份";
            else if ($.inArray("以上皆無", underprivileged2) >= 0) {
                if (underprivileged2.length > 1) {
                    err += "「社會弱勢身份」設定異常，當選擇「以上皆無」時不可再選其他身份";
                }
                else {
                    $(this).attr("data-value", "n");
                }
            }
            else
                $(this).attr("data-value", "y");
        }
        else {
            if ($(this).attr("data-value") == undefined || $(this).attr("data-value") == "") {
                err += $("#" + qid + " .q").text() + "\n";
            }
        }
    });

    if (err != "") {
        var msg = "您有尚未作答或不符合申請條件的項目：\n\n" + err;
        alert(msg);
        return;
    }

    var age = parseInt($("#age").val());
    if (age < 18) {
        if ($("#s1q02").attr("data-value") != "2") {
            alert("申請人年齡應大於18歲");
            $("#s2q03 alert-info").html("申請人年齡應大於18歲");
            return;
        }
    }


    var family = parseInt($("#family").val());
    var familyChilds = parseInt($("#familyChilds").val());

    $("#result_child").html(familyChilds.toString());

    var marriage = $(".marriage").attr("data-value"); //婚姻狀態
    var group1 = $(".group1").attr("data-value"); //經濟弱勢
    var group2 = $(".group2").attr("data-value"); //社會弱勢

    var level = "第二級";
    var m = parseInt($("#subsidyAmountLv2").val());
    if ((family >= 2 && group1 == "低收入戶") || (family >= 3 && (group1 == "低收入戶" || group1 == "中低收入戶"))) {
        level = "第一級";
        m = parseInt($("#subsidyAmountLv1").val());
    }
    else if (family == 1 && age < 40 && group1 == "n" && group2 == "n") {
        level = "第三級";
        m = parseInt($("#subsidyAmountLv3").val());
    }
    else {
        level = "第二級";
        m = parseInt($("#subsidyAmountLv2").val());
    }
    $("#subsidy_level").html(level);
    $("#subsidy_money").html(m);
    var scope = 1.0;
    var subsidyDescription = [];
    if (marriage == "1" && age < 40) {
        if (scope < 1.2) scope = 1.2;
        subsidyDescription.push("<span>單身青年：1.2倍</span>");
    }
    if (marriage == "2") {
        if (scope < 1.3) scope = 1.3;
        subsidyDescription.push("<span>新婚家庭：1.3倍</span>");
    }
    if (group1 == "低收入戶" || group1 == "中低收入戶") {
        if (scope < 1.4) scope = 1.4;
        subsidyDescription.push("<span>經濟弱勢：1.4倍</span>");
    }
    if (group2 == "y") {
        if (scope < 1.2) scope = 1.2;
        subsidyDescription.push("<span>社會弱勢：1.2倍</span>");
    }
    if (familyChilds > 0) {
        var s = 1.2 + (0.2 * familyChilds);
        if (scope < s) scope = s;
        subsidyDescription.push("<span>育有未成年子女(含胎兒)家庭(共" + familyChilds + "人)：" + s + "倍</span>");
    }
    if (subsidyDescription.length > 0) {
        var s = "";
        for (var i = 0; i < subsidyDescription.length - 1; i++) {
            s += subsidyDescription[i];
        }
        s += subsidyDescription[subsidyDescription.length - 1];
        $("#subsidyDescription").html(s);
    }
    else {
        $("#subsidyDescription").html("");
    }


    var subsidy_money2 = m * scope;
    $("#subsidy_scale").html(scope.toString());
    $("#subsidy_money2").html(subsidy_money2.toString());
    //$(".step1").hide();
    //$(".step2").hide();
    $(".step2 .submit").hide();
    $(".step3").show();
    goToTop("step3");
}

function goToTop(id) {
    var $body = (window.opera) ? (document.compatMode == "CSS1Compat" ? $('html') : $('body')) : $('html,body');
    if ($("#" + id).length > 0) {
        $body.animate({ scrollTop: $("#" + id).offset().top }, 0);
    }
}



